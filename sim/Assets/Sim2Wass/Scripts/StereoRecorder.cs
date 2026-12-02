// 双目同步记录与导出
//
// 设计要点：
//  1. 不用 cam.Render() 手动渲染，而是在 WaitForEndOfFrame 之后读回相机已经渲染好的
//     RenderTexture。这样走正常渲染管线，Crest 的海面 LOD 更新顺序才是对的。
//  2. 用 Time.captureFramerate 固定时间步，保证可复现。编辑器里默认能跑到约 480 fps，
//     不固定时间步的话导出的序列没有稳定的时间基准。
//  3. 每帧同时落盘左右图 + 相机位姿 + 船体姿态 + 机体系 IMU，四者严格对应。
//
// 产出结构（对齐说明书的数据集契约）：
//   <输出目录>/
//   |- input/cam0/00000000.png ...
//   |- input/cam1/00000000.png ...
//   |- metadata/poses.json
//   |- metadata/imu.json
//   \- manifest.json

using System;
using System.Collections;
using System.Collections.Generic;
using System.IO;
using System.Text;
using UnityEngine;

namespace Sim2Wass
{
    [DisallowMultipleComponent]
    public class StereoRecorder : MonoBehaviour
    {
        [Header("引用")]
        public CameraRig Rig;
        public AttitudeRecorder Attitude;
        public VesselPathController PathController;
        public TruthGridSampler TruthSampler;
        public FixedBuoySampler Buoy;

        [Header("记录参数")]
        [Tooltip("输出根目录。留空则用 <工程同级>/datasets/<运行名>")]
        public string OutputRoot = "";

        [Tooltip("本次运行的名字，作为输出子目录")]
        public string RunName = "run_000";

        [Tooltip("记录的帧数")]
        public int FrameCount = 60;

        [Tooltip("固定时间步（秒）。论文 B 的采集是 2 Hz，即 0.5")]
        public float DeltaTime = 0.5f;

        [Tooltip("开始记录前先空跑若干帧，等海面与船体稳定")]
        public int WarmupFrames = 30;

        [Tooltip("记录完成后退出（命令行批量运行时用）")]
        public bool QuitWhenDone = false;

        [Tooltip("进入播放模式就自动开始记录。默认关闭，避免手动预览时误触发。" +
                 "命令行批量导出时由编辑器脚本打开。")]
        public bool AutoStartOnPlay = false;

        [Tooltip("是否导出右相机（cam1）。论文 B 只用单目，练 ViAt 时可以关掉，" +
                 "省一半磁盘、也省一半 PNG 编码时间；跑 WASS 立体时必须开。")]
        public bool WriteCam1 = true;

        [Header("运行状态（只读）")]
        public bool IsRecording;
        public int RecordedFrames;

        [Serializable]
        public class FrameMeta
        {
            public int frame;
            public float t;
            public float[] cam0_world = new float[16];
            public float[] cam1_world = new float[16];
            public float yawDeg, pitchDeg, rollDeg;
            public float px, py, pz;
            public float qx, qy, qz, qw;
            public float ax, ay, az, gx, gy, gz;
        }

        readonly List<FrameMeta> _frames = new List<FrameMeta>();
        readonly List<float[]> _truthZ = new List<float[]>();
        readonly List<float[]> _buoyZ = new List<float[]>();
        string _runDir;
        int _pendingTruthFrame = -1;
        int _pendingBuoyFrame = -1;

        public string RunDirectory => _runDir;

        void Start()
        {
            if (AutoStartOnPlay) BeginRecording();
        }

        /// <summary>供外部（编辑器脚本）启动记录。</summary>
        public void BeginRecording()
        {
            if (IsRecording)
            {
                Debug.LogWarning("[StereoRecorder] 已经在记录中");
                return;
            }
            StartCoroutine(RecordRoutine());
        }

        IEnumerator RecordRoutine()
        {
            if (Rig == null) Rig = FindObjectOfType<CameraRig>();
            if (Rig == null || Rig.Cam0 == null)
            {
                Debug.LogError("[StereoRecorder] 找不到相机支架");
                yield break;
            }

            if (!Rig.IsStereo)
            {
                Debug.LogWarning("[StereoRecorder] 相机支架 Baseline <= 0，当前是单目。" +
                                 "要导出双目请把 Baseline 设为大于 0。");
            }

            if (Attitude == null) Attitude = FindObjectOfType<AttitudeRecorder>();
            if (TruthSampler == null) TruthSampler = FindObjectOfType<TruthGridSampler>();

            _runDir = ResolveRunDir();
            Directory.CreateDirectory(Path.Combine(_runDir, "input/cam0"));
            Directory.CreateDirectory(Path.Combine(_runDir, "input/cam1"));
            Directory.CreateDirectory(Path.Combine(_runDir, "metadata"));

            _frames.Clear();
            _truthZ.Clear();
            _buoyZ.Clear();
            _pendingTruthFrame = -1;
            _pendingBuoyFrame = -1;
            if (Attitude != null) Attitude.Clear();

            if (TruthSampler != null)
            {
                TruthSampler.Init();
                Debug.Log($"[StereoRecorder] 真值网格已初始化：{TruthSampler.Nx}x{TruthSampler.Ny} " +
                          $"= {TruthSampler.PointCount} 点，" +
                          $"覆盖 {TruthSampler.AreaSizeX}x{TruthSampler.AreaSizeY} m，" +
                          $"中心在船前 {TruthSampler.CenterForward} m");
            }
            else
            {
                Debug.LogWarning("[StereoRecorder] 没有 TruthGridSampler，本次不导出波面真值");
            }

            if (Buoy == null) Buoy = FindObjectOfType<FixedBuoySampler>();
            if (Buoy == null)
            {
                Debug.LogWarning("[StereoRecorder] 没有 FixedBuoySampler，本次不导出定点浮标时序");
            }

            IsRecording = true;
            RecordedFrames = 0;

            var prevCaptureFramerate = Time.captureFramerate;
            var prevMaxDelta = Time.maximumDeltaTime;
            var fps = DeltaTime > 1e-4f ? Mathf.RoundToInt(1f / DeltaTime) : 0;

            // 只固定"渲染/采样"的时间步，**绝对不要**改 Time.fixedDeltaTime。
            // 物理步长必须保持很小：浮力是弹簧系统，步长过大会让显式积分发散
            // （实测把 fixedDeltaTime 设成 0.5 时船的位置会直接飙到 1e15 量级）。
            // 正确做法是让 Unity 在一个采样间隔内跑多个物理步：captureFramerate 设为 N 时，
            // 每帧 deltaTime = 1/N，Unity 会自动执行 (1/N)/fixedDeltaTime 次物理步。
            Time.captureFramerate = fps;
            Time.maximumDeltaTime = Mathf.Max(Time.maximumDeltaTime, DeltaTime * 2f);

            Rig.BeginOffscreenCapture();

            Debug.Log($"[StereoRecorder] 开录：{_runDir}  帧数={FrameCount}  dt={DeltaTime}s ({fps} Hz)  " +
                      $"立体={Rig.IsStereo}  预热={WarmupFrames} 帧");

            for (var i = 0; i < WarmupFrames; i++) yield return new WaitForEndOfFrame();

            // 预热期内也持续提交查询，保证进入正式记录时上一帧结果已经可用
            if (TruthSampler != null)
            {
                for (var i = 0; i < 3; i++)
                {
                    yield return new WaitForEndOfFrame();
                    StepTruth(-1);
                }
            }

            // 浮标要在船体姿态稳定、航向对准路径之后再锚定，
            // 否则会按初始朝向布放，把浮标甩到船尾方向去（实测踩过这个坑）。
            // 另外它的查询同样是异步双缓冲，锚定后还要多提交几帧把管道冲干净。
            if (Buoy != null)
            {
                var anchor = PathController != null
                    ? PathController.transform
                    : (Attitude != null ? Attitude.transform : transform);
                Buoy.Init(anchor.position, anchor.forward);

                for (var i = 0; i < 5; i++)
                {
                    yield return new WaitForEndOfFrame();
                    StepBuoy(-1);
                }
            }

            for (var i = 0; i < FrameCount; i++)
            {
                yield return new WaitForEndOfFrame();

                // 先提交本帧查询并取回上一帧的结果（异步双缓冲，结果对应上一次提交）
                if (TruthSampler != null) StepTruth(i);
                if (Buoy != null) StepBuoy(i);

                CaptureOneFrame(i);
                RecordedFrames = i + 1;
            }

            // 再走一帧，把最后一帧的真值取回来
            if (TruthSampler != null)
            {
                yield return new WaitForEndOfFrame();
                StepTruth(-1);
            }

            if (Buoy != null)
            {
                yield return new WaitForEndOfFrame();
                StepBuoy(-1);
            }

            WriteMetadata();

            Rig.EndOffscreenCapture();
            Time.captureFramerate = prevCaptureFramerate;
            Time.maximumDeltaTime = prevMaxDelta;

            IsRecording = false;
            Debug.Log($"[StereoRecorder] 完成：{RecordedFrames} 帧 → {_runDir}");

            FinishAndMaybeQuit();
        }

        void FinishAndMaybeQuit()
        {
            if (!QuitWhenDone) return;
#if UNITY_EDITOR
            UnityEditor.EditorApplication.Exit(0);
#else
            Application.Quit(0);
#endif
        }

        /// <summary>
        /// 提交一次真值网格采样，并把本次取回的（属于上一次提交的）结果配对给对应的帧。
        /// frameIndex 传 -1 表示当前不在记录帧上（预热或收尾）。
        /// </summary>
        void StepTruth(int frameIndex)
        {
            var src = PathController != null
                ? PathController.transform
                : (Attitude != null ? Attitude.transform : transform);

            var got = TruthSampler.SubmitAndRetrieve(src.position, src.forward);

            if (got && _pendingTruthFrame >= 0 && _pendingTruthFrame < FrameCount)
            {
                var dst = EnsureTruthSlot(_pendingTruthFrame);
                Array.Copy(TruthSampler.Heights, dst, TruthSampler.PointCount);
            }

            _pendingTruthFrame = frameIndex;
        }

        float[] EnsureTruthSlot(int index)
        {
            while (_truthZ.Count <= index) _truthZ.Add(null);
            if (_truthZ[index] == null) _truthZ[index] = new float[TruthSampler.PointCount];
            return _truthZ[index];
        }

        /// <summary>
        /// 提交一次定点浮标查询，并把取回的（属于上一次提交的）结果配对给对应的帧。
        /// 与 StepTruth 同样的异步双缓冲语义。
        /// </summary>
        void StepBuoy(int frameIndex)
        {
            var src = PathController != null
                ? PathController.transform
                : (Attitude != null ? Attitude.transform : transform);

            var got = Buoy.SubmitAndRetrieve(src.position);

            if (got && _pendingBuoyFrame >= 0 && _pendingBuoyFrame < FrameCount)
            {
                var dst = EnsureBuoySlot(_pendingBuoyFrame);
                Array.Copy(Buoy.Heights, dst, Buoy.Heights.Length);
            }

            _pendingBuoyFrame = frameIndex;
        }

        float[] EnsureBuoySlot(int index)
        {
            while (_buoyZ.Count <= index) _buoyZ.Add(null);
            if (_buoyZ[index] == null) _buoyZ[index] = new float[Buoy.Heights.Length];
            return _buoyZ[index];
        }

        void WriteBuoy()
        {
            if (Buoy == null) return;

            var dir = Path.Combine(_runDir, "truth");
            Directory.CreateDirectory(dir);

            var n = Buoy.Heights != null ? Buoy.Heights.Length : 0;
            var missing = 0;

            var sb = new StringBuilder();
            sb.AppendLine("{");
            sb.AppendLine($"  \"count\": {FrameCount},");
            sb.AppendLine($"  \"dt_s\": {Inv(DeltaTime)},");
            sb.AppendLine($"  \"n_buoys\": {n},");
            sb.AppendLine("  \"frame\": \"world-fixed points; heave = water surface height (m); Eulerian time series\",");

            // 浮标世界坐标（x, z）
            sb.Append("  \"world_xz\": [");
            for (var i = 0; i < n; i++)
            {
                var p = Buoy.WorldPoints[i];
                sb.Append($"[{Inv(p.x)}, {Inv(p.z)}]");
                if (i < n - 1) sb.Append(", ");
            }
            sb.AppendLine("],");

            // 逐帧逐浮标的高度
            sb.AppendLine("  \"heave_m\": [");
            for (var t = 0; t < FrameCount; t++)
            {
                var slot = t < _buoyZ.Count ? _buoyZ[t] : null;
                if (slot == null) missing++;
                sb.Append("    [");
                for (var i = 0; i < n; i++)
                {
                    sb.Append(slot != null ? Inv(slot[i]) : "null");
                    if (i < n - 1) sb.Append(", ");
                }
                sb.AppendLine(t < FrameCount - 1 ? "]," : "]");
            }
            sb.AppendLine("  ]");
            sb.AppendLine("}");
            File.WriteAllText(Path.Combine(dir, "buoy.json"), sb.ToString());

            Debug.Log($"[StereoRecorder] 浮标时序已写出：{FrameCount} 帧 x {n} 个浮标，" +
                      $"缺失 {missing} 帧，末帧浮标距船 {Buoy.LastDistance:F1} m → truth/buoy.json");
            if (Buoy.LastDistance > Buoy.MaxValidDistance)
            {
                Debug.LogWarning($"[StereoRecorder] 浮标距船 {Buoy.LastDistance:F1} m，超过可信上限 " +
                                 $"{Buoy.MaxValidDistance:F0} m —— 固定浮标已飘出 Crest 查询域，末段读数不可信。" +
                                 "建议降低 SIM2WASS_SPEED 或减少 SIM2WASS_FRAMES。");
            }
        }

        void WriteTruth()
        {
            if (TruthSampler == null) return;

            var dir = Path.Combine(_runDir, "truth");
            Directory.CreateDirectory(dir);

            var missing = 0;
            var empty = new float[TruthSampler.PointCount];

            // Z 立方体：count x Ny x Nx，单位米，float32 小端
            using (var fs = new FileStream(Path.Combine(dir, "Z_meters.bin"), FileMode.Create))
            using (var bw = new BinaryWriter(fs))
            {
                for (var t = 0; t < FrameCount; t++)
                {
                    var slot = t < _truthZ.Count ? _truthZ[t] : null;
                    if (slot == null) { missing++; slot = empty; }
                    for (var k = 0; k < slot.Length; k++) bw.Write(slot[k]);
                }
            }

            var g = new StringBuilder();
            g.AppendLine("{");
            g.AppendLine($"  \"nx\": {TruthSampler.Nx},");
            g.AppendLine($"  \"ny\": {TruthSampler.Ny},");
            g.AppendLine($"  \"count\": {FrameCount},");
            g.AppendLine($"  \"area_size_x_m\": {Inv(TruthSampler.AreaSizeX)},");
            g.AppendLine($"  \"area_size_y_m\": {Inv(TruthSampler.AreaSizeY)},");
            g.AppendLine($"  \"center_forward_m\": {Inv(TruthSampler.CenterForward)},");
            g.AppendLine($"  \"center_lateral_m\": {Inv(TruthSampler.CenterLateral)},");
            g.AppendLine($"  \"dx_m\": {Inv(TruthSampler.AreaSizeX / Mathf.Max(1, TruthSampler.Nx - 1))},");
            g.AppendLine($"  \"dy_m\": {Inv(TruthSampler.AreaSizeY / Mathf.Max(1, TruthSampler.Ny - 1))},");
            g.AppendLine("  \"dtype\": \"float32\",");
            g.AppendLine("  \"byte_order\": \"little_endian\",");
            g.AppendLine("  \"axes\": [\"count\", \"Y\", \"X\"],");
            g.AppendLine("  \"order\": \"C\" ,");
            g.AppendLine("  \"units\": \"meters\",");
            g.AppendLine("  \"frame\": \"boat-relative horizontal frame: X = bow direction, Y = starboard (right)\",");
            g.AppendLine($"  \"missing_frames\": {missing}");
            g.AppendLine("}");
            File.WriteAllText(Path.Combine(dir, "grid.json"), g.ToString());

            Debug.Log($"[StereoRecorder] 真值已写出：{FrameCount} 帧 x {TruthSampler.Ny} x {TruthSampler.Nx}，" +
                      $"缺失 {missing} 帧 → {dir}");
        }

        void CaptureOneFrame(int index)
        {
            SaveRenderTexture(Rig.Rt0, Path.Combine(_runDir, $"input/cam0/{index:D8}.png"));
            if (WriteCam1 && Rig.IsStereo && Rig.Rt1 != null)
            {
                SaveRenderTexture(Rig.Rt1, Path.Combine(_runDir, $"input/cam1/{index:D8}.png"));
            }

            var meta = new FrameMeta { frame = index, t = Time.time };
            FillMatrix(meta.cam0_world, Rig.Cam0.transform.localToWorldMatrix);
            if (Rig.Cam1 != null) FillMatrix(meta.cam1_world, Rig.Cam1.transform.localToWorldMatrix);

            if (Attitude != null && Attitude.Count > 0)
            {
                var a = Attitude.Samples[Attitude.Count - 1];
                meta.yawDeg = a.yawDeg;
                meta.pitchDeg = a.pitchDeg;
                meta.rollDeg = a.rollDeg;
                meta.px = a.px;
                meta.py = a.py;
                meta.pz = a.pz;
                meta.qx = a.qx;
                meta.qy = a.qy;
                meta.qz = a.qz;
                meta.qw = a.qw;
                meta.ax = a.ax;
                meta.ay = a.ay;
                meta.az = a.az;
                meta.gx = a.gx;
                meta.gy = a.gy;
                meta.gz = a.gz;
            }

            _frames.Add(meta);
        }

        static void FillMatrix(float[] dst, Matrix4x4 m)
        {
            for (var r = 0; r < 4; r++)
            {
                for (var c = 0; c < 4; c++) dst[r * 4 + c] = m[r, c];
            }
        }

        // 说明：Unity 渲染到 RenderTexture 后，贴图内容相对屏幕是上下翻转的，
        // 这里通过 ReadPixels 读回再编码 PNG，得到的图像方向与直接看 Game 视图一致，
        // 可直接当作 OpenCV 图像使用（第一行在顶部）。
        static void SaveRenderTexture(RenderTexture rt, string path)
        {
            if (rt == null)
            {
                Debug.LogWarning($"[StereoRecorder] RenderTexture 为空，跳过 {path}");
                return;
            }

            var prev = RenderTexture.active;
            try
            {
                RenderTexture.active = rt;
                var tex = new Texture2D(rt.width, rt.height, TextureFormat.RGB24, false);
                tex.ReadPixels(new Rect(0, 0, rt.width, rt.height), 0, 0);
                tex.Apply();
                File.WriteAllBytes(path, tex.EncodeToPNG());
                Destroy(tex);
            }
            finally
            {
                RenderTexture.active = prev;
            }
        }

        string ResolveRunDir()
        {
            var root = OutputRoot;
            if (string.IsNullOrEmpty(root))
            {
                // 优先用环境变量指定的数据集根目录（例如放到大容量 NTFS 盘）
                root = Environment.GetEnvironmentVariable("SIM2WASS_DATASET_ROOT");
            }
            if (string.IsNullOrEmpty(root))
            {
                // 默认：Application.dataPath = <工程>/Assets，往上两级即工程根的同级
                root = Path.GetFullPath(Path.Combine(Application.dataPath, "../../datasets"));
            }
            return Path.Combine(root, RunName);
        }

        void WriteMetadata()
        {
            WriteTruth();
            WriteBuoy();
            if (Attitude != null)
            {
                Attitude.WriteImuJson(Path.Combine(_runDir, "metadata/imu.json"));
            }

            var sb = new StringBuilder();
            sb.AppendLine("[");
            for (var i = 0; i < _frames.Count; i++)
            {
                var f = _frames[i];
                sb.AppendLine("  {");
                sb.AppendLine($"    \"frame\": {f.frame},");
                sb.AppendLine($"    \"t_s\": {Inv(f.t)},");
                sb.AppendLine($"    \"cam0_world\": {MatJson(f.cam0_world)},");
                sb.AppendLine($"    \"cam1_world\": {MatJson(f.cam1_world)},");
                sb.AppendLine("    \"boat_pose\": {");
                sb.AppendLine($"      \"roll_rad\": {Inv(f.rollDeg * Mathf.Deg2Rad)},");
                sb.AppendLine($"      \"pitch_rad\": {Inv(f.pitchDeg * Mathf.Deg2Rad)},");
                sb.AppendLine($"      \"yaw_rad\": {Inv(f.yawDeg * Mathf.Deg2Rad)},");
                sb.AppendLine($"      \"surge_m\": {Inv(f.px)}, \"sway_m\": {Inv(f.pz)}, \"heave_m\": {Inv(f.py)},");
                sb.AppendLine($"      \"quaternion_xyzw\": [{Inv(f.qx)}, {Inv(f.qy)}, {Inv(f.qz)}, {Inv(f.qw)}]");
                sb.AppendLine("    },");
                sb.AppendLine("    \"imu_body\": {");
                sb.AppendLine($"      \"accelerometer_mps2\": [{Inv(f.ax)}, {Inv(f.ay)}, {Inv(f.az)}],");
                sb.AppendLine($"      \"gyroscope_radps\": [{Inv(f.gx)}, {Inv(f.gy)}, {Inv(f.gz)}]");
                sb.AppendLine("    }");
                sb.AppendLine(i == _frames.Count - 1 ? "  }" : "  },");
            }
            sb.AppendLine("]");
            File.WriteAllText(Path.Combine(_runDir, "metadata/poses.json"), sb.ToString());

            var m2 = new StringBuilder();
            m2.AppendLine("{");
            m2.AppendLine($"  \"name\": \"{RunName}\",");
            m2.AppendLine($"  \"frame_count\": {_frames.Count},");
            m2.AppendLine($"  \"dt_s\": {Inv(DeltaTime)},");
            m2.AppendLine($"  \"fps\": {(DeltaTime > 1e-4f ? Mathf.RoundToInt(1f / DeltaTime) : 0)},");
            m2.AppendLine($"  \"baseline_m\": {Inv(Rig.Baseline)},");
            m2.AppendLine($"  \"stereo\": {(Rig.IsStereo ? "true" : "false")},");
            m2.AppendLine($"  \"image_width\": {Rig.Model.width},");
            m2.AppendLine($"  \"image_height\": {Rig.Model.height},");
            m2.AppendLine($"  \"fx\": {Inv(Rig.Model.fx)}, \"fy\": {Inv(Rig.Model.fy)},");
            m2.AppendLine($"  \"cx\": {Inv(Rig.Model.cx)}, \"cy\": {Inv(Rig.Model.cy)},");
            m2.AppendLine("  \"units\": \"meters\",");
            m2.AppendLine("  \"axis_up\": \"Y\",");
            m2.AppendLine("  \"coordinate_handedness\": \"left\",");
            var imuFrame = Attitude != null && Attitude.Subject != null
                ? Attitude.Subject.name
                : "BoatProbes";
            m2.AppendLine($"  \"imu_frame\": \"{imuFrame} local axes\",");
            m2.AppendLine("  \"imu_path\": \"metadata/imu.json\",");
            m2.AppendLine($"  \"imu_sample_rate_hz\": {Inv(Attitude != null ? Attitude.ImuSampleRateHz : 0f)},");
            m2.AppendLine("  \"accelerometer_units\": \"m/s^2 proper acceleration\",");
            m2.AppendLine("  \"gyroscope_units\": \"rad/s body angular velocity\",");
            m2.AppendLine("  \"mean_sea_plane\": {\"point\": [0,0,0], \"normal\": [0,1,0]}");
            m2.AppendLine("}");
            File.WriteAllText(Path.Combine(_runDir, "manifest.json"), m2.ToString());
        }

        // 用 double 形参：相机内参是 double，位姿量是 float，统一走这里格式化，
        // 并固定用不变文化，避免小数点受系统区域设置影响。
        static string Inv(double v) => v.ToString("G9", System.Globalization.CultureInfo.InvariantCulture);

        static string MatJson(float[] m)
        {
            var sb = new StringBuilder("[");
            for (var r = 0; r < 4; r++)
            {
                sb.Append("[");
                for (var c = 0; c < 4; c++)
                {
                    sb.Append(Inv(m[r * 4 + c]));
                    if (c < 3) sb.Append(", ");
                }
                sb.Append(r < 3 ? "], " : "]");
            }
            sb.Append("]");
            return sb.ToString();
        }
    }
}
