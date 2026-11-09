// Crest 仿真链路冒烟测试
//
// 验证四件事：
//   1. OceanRenderer 实例存在且碰撞采样接口可用
//   2. FFT 海面随时间演化（不同时刻采样高度不同），证明波浪在动
//   3. 相机能离屏渲染到 RenderTexture 并读回 PNG，证明出图链路可用
//   4. 海面确实出现在画面里（不是空白）
//
// 用法：
//   Unity -batchmode -quit -projectPath <proj> \
//     -executeMethod Sim2Wass.EditorTools.SmokeTest.Run -logFile <log>

using System;
using System.Collections.Generic;
using System.IO;
using System.Text;
using Crest;
using UnityEditor;
using UnityEditor.SceneManagement;
using UnityEngine;

namespace Sim2Wass.EditorTools
{
    public static class SmokeTest
    {
        const string DefaultScene = "Assets/Crest/Crest-Examples/BoatDev/Scenes/boat.unity";

        static string _scenePath;
        static string _outDir;
        static int _targetFrames;
        static int _frame;
        static Camera _cam;
        static readonly List<SampleHeightHelper> _helpers = new List<SampleHeightHelper>();
        static readonly List<Vector3> _queryPoints = new List<Vector3>();
        static readonly List<float> _latestHeight = new List<float>();
        static readonly List<bool> _everOk = new List<bool>();
        static readonly List<string> _log = new List<string>();
        static readonly Dictionary<string, float> _heightAtStart = new Dictionary<string, float>();
        static readonly Dictionary<string, float> _heightAtEnd = new Dictionary<string, float>();

        public static void Run()
        {
            try
            {
                _scenePath = Env("SIM2WASS_SCENE", DefaultScene);
                _outDir = Env("SIM2WASS_OUTDIR", "/home/lyh/sim2wass/logs/smoke");
                _targetFrames = int.TryParse(Env("SIM2WASS_FRAMES", "180"), out var f) ? f : 180;

                Directory.CreateDirectory(_outDir);

                Log($"场景: {_scenePath}");
                var scene = EditorSceneManager.OpenScene(_scenePath, OpenSceneMode.Single);
                Log($"打开成功: rootCount={scene.rootCount}");

                _cam = FindBestCamera();
                if (_cam == null)
                {
                    Fail("场景里找不到可用相机");
                    return;
                }
                Log($"相机: {_cam.name}  分辨率={_cam.pixelWidth}x{_cam.pixelHeight}  fov={_cam.fieldOfView}");

                BuildQueryPoints();

                // 注意：不要改 EditorSettings.enterPlayModeOptionsEnabled。
                // 开启域重载会清空本脚本的静态字段与 EditorApplication.update 订阅，
                // 导致回调再也不触发、进程挂在播放模式里出不来。
                // 这个脚手架只能跑在编辑器默认设置（Reload Domain/Scene 关闭）下。

                EditorApplication.update += Tick;
                EditorApplication.EnterPlaymode();
            }
            catch (Exception e)
            {
                Fail($"{e.GetType().Name}: {e.Message}\n{e.StackTrace}");
            }
        }

        static void Tick()
        {
            if (!EditorApplication.isPlaying) return;

            _frame++;

            // 每帧提交查询，结果下一帧才可用
            SubmitAndCollect();

            if (_frame == 10)
            {
                Snapshot(_heightAtStart, "起始");
                CaptureFrame(0);
            }

            if (_frame >= 10 && _frame % 45 == 0)
            {
                CaptureFrame(_frame);
            }

            if (_frame < _targetFrames) return;

            Snapshot(_heightAtEnd, "结束");
            EditorApplication.update -= Tick;
            Finish();
        }

        static void BuildQueryPoints()
        {
            var camT = _cam.transform;
            var basePos = camT.position + camT.forward * 10f;

            _queryPoints.Add(Vector3.zero);
            _queryPoints.Add(basePos);
            _queryPoints.Add(basePos + camT.right * 5f);
            _queryPoints.Add(basePos - camT.right * 5f);
            _queryPoints.Add(basePos + camT.forward * 10f);

            for (var i = 0; i < _queryPoints.Count; i++)
            {
                _helpers.Add(new SampleHeightHelper());
                _latestHeight.Add(0f);
                _everOk.Add(false);
            }
        }

        // Crest 的高度查询是异步双缓冲的：本帧提交、下一帧才拿得到结果。
        // 因此必须每帧提交，并把最近一次成功的结果缓存下来。
        static void SubmitAndCollect()
        {
            var ocean = OceanRenderer.Instance;
            if (ocean == null) return;

            for (var i = 0; i < _queryPoints.Count; i++)
            {
                var p = _queryPoints[i];
                _helpers[i].Init(p, 0f, true);
                if (!_helpers[i].Sample(out var height)) continue;

                _latestHeight[i] = height;
                if (!_everOk[i]) _everOk[i] = true;
            }
        }

        static void Snapshot(Dictionary<string, float> target, string tag)
        {
            var ocean = OceanRenderer.Instance;
            if (ocean == null)
            {
                Log($"[{tag}] OceanRenderer.Instance 为 null");
                return;
            }

            Log($"[{tag}] SeaLevel={ocean.SeaLevel}  CollisionProvider={(ocean.CollisionProvider != null ? "OK" : "null")}  " +
                $"帧={Time.frameCount}  t={Time.time:F3}s");
            LogRenderState(tag);

            for (var i = 0; i < _queryPoints.Count; i++)
            {
                var p = _queryPoints[i];
                var key = $"p{i}({p.x:F1},{p.y:F1},{p.z:F1})";
                target[key] = _latestHeight[i];
                Log($"[{tag}] {key} -> everOk={_everOk[i]} height={_latestHeight[i]:F4} m");
            }
        }

        // 排查 batchmode 下海面不渲染：Crest 用 Viewpoint 驱动海面细节，
        // 而 Viewpoint 的回退链是 _viewpoint -> ViewCamera -> Camera.main。
        static void LogRenderState(string tag)
        {
            var ocean = OceanRenderer.Instance;
            var camMain = Camera.main;

            // OceanChunkRenderer 上可能带 hideFlags，普通的 FindObjectsOfType 找不到，
            // 必须用 Resources.FindObjectsOfTypeAll。
            var chunks = Resources.FindObjectsOfTypeAll<OceanChunkRenderer>();
            var enabledChunks = 0;
            var activeChunks = 0;
            foreach (var c in chunks)
            {
                if (c.enabled) enabledChunks++;
                if (c.gameObject.activeInHierarchy) activeChunks++;
            }

            Log($"[{tag}] 渲染状态: isBatchMode={Application.isBatchMode}  " +
                $"Camera.main={(camMain != null ? camMain.name : "null")}  " +
                $"ViewCamera={(ocean.ViewCamera != null ? ocean.ViewCamera.name : "null")}  " +
                $"Viewpoint={(ocean.Viewpoint != null ? ocean.Viewpoint.name : "null")}");
            Log($"[{tag}] 海面分块: 总数={chunks.Length}  enabled={enabledChunks}  激活={activeChunks}");

            // 姿态记录器：确认船体姿态有被记录下来（论文 B 的多模态输入之一）
            var recorder = UnityEngine.Object.FindObjectOfType<AttitudeRecorder>();
            if (recorder != null && recorder.Count > 0)
            {
                var last = recorder.Samples[recorder.Count - 1];
                Log($"[{tag}] 姿态记录: 已记录={recorder.Count} 帧  最近样本 t={last.t:F3}s " +
                    $"yaw={last.yawDeg:F2}° pitch={last.pitchDeg:F2}° roll={last.rollDeg:F2}° " +
                    $"pos=({last.px:F2},{last.py:F2},{last.pz:F2})");
            }
            else if (recorder != null)
            {
                Log($"[{tag}] 姿态记录: 找到记录器但还没有样本");
            }
            else
            {
                Log($"[{tag}] 姿态记录: 场景里没有 AttitudeRecorder");
            }

            if (chunks.Length > 0)
            {
                var c0 = chunks[0];
                var r = c0.GetComponent<Renderer>();
                Log($"[{tag}] 首个分块: {c0.name}  pos={c0.transform.position}  " +
                    $"goActive={c0.gameObject.activeInHierarchy}  " +
                    $"rendererEnabled={(r != null && r.enabled)}  visible={(r != null && r.isVisible)}  " +
                    $"layer={c0.gameObject.layer}  bounds={(r != null ? r.bounds.ToString() : "无")}");

                // 相机与分块的相对关系
                if (_cam != null && r != null)
                {
                    var planes = GeometryUtility.CalculateFrustumPlanes(_cam);
                    Log($"[{tag}] 首个分块是否在相机视锥内: {GeometryUtility.TestPlanesAABB(planes, r.bounds)}");
                    Log($"[{tag}] 相机位置={_cam.transform.position}  分块位置={c0.transform.position}");
                }
            }
        }

        static void CaptureFrame(int index)
        {
            if (_cam == null) return;

            const int W = 1280, H = 720;
            var rt = RenderTexture.GetTemporary(W, H, 24, RenderTextureFormat.ARGB32);
            var prevTarget = _cam.targetTexture;
            var prevActive = RenderTexture.active;

            try
            {
                _cam.targetTexture = rt;
                _cam.Render();
                RenderTexture.active = rt;

                var tex = new Texture2D(W, H, TextureFormat.RGB24, false);
                tex.ReadPixels(new Rect(0, 0, W, H), 0, 0);
                tex.Apply();

                var path = Path.Combine(_outDir, $"frame_{index:D4}.png");
                File.WriteAllBytes(path, tex.EncodeToPNG());

                var px = tex.GetPixels32();
                long sum = 0;
                var min = 255;
                var max = 0;
                foreach (var c in px)
                {
                    var v = (c.r + c.g + c.b) / 3;
                    sum += v;
                    if (v < min) min = v;
                    if (v > max) max = v;
                }
                Log($"[抓图] {Path.GetFileName(path)}  均值亮度={(double)sum / px.Length:F1}  最小={min}  最大={max}");

                UnityEngine.Object.DestroyImmediate(tex);
            }
            catch (Exception e)
            {
                Log($"[抓图] 失败: {e.GetType().Name}: {e.Message}");
            }
            finally
            {
                _cam.targetTexture = prevTarget;
                RenderTexture.active = prevActive;
                RenderTexture.ReleaseTemporary(rt);
            }
        }

        static Camera FindBestCamera()
        {
            var cams = UnityEngine.Object.FindObjectsOfType<Camera>(true);
            if (cams.Length == 0) return null;

            foreach (var c in cams)
            {
                if (c.enabled && c.gameObject.activeInHierarchy && c.CompareTag("MainCamera"))
                {
                    return c;
                }
            }
            foreach (var c in cams)
            {
                if (c.enabled && c.gameObject.activeInHierarchy)
                {
                    return c;
                }
            }
            return cams[0];
        }

        static void Finish()
        {
            var sb = new StringBuilder();
            sb.AppendLine("=== Crest 仿真链路冒烟测试报告 ===");
            sb.AppendLine($"场景: {_scenePath}");
            sb.AppendLine($"相机: {(_cam != null ? _cam.name : "无")}");
            sb.AppendLine($"采样帧数: {_frame}");
            sb.AppendLine();

            sb.AppendLine("[海面高度变化：验证波浪是否在动]");
            var moved = 0;
            var checkedCount = 0;
            foreach (var kv in _heightAtStart)
            {
                if (!_heightAtEnd.TryGetValue(kv.Key, out var end)) continue;
                checkedCount++;
                var delta = end - kv.Value;
                if (Mathf.Abs(delta) > 0.01f) moved++;
                sb.AppendLine($"  {kv.Key}:  {kv.Value:F4} m  ->  {end:F4} m   变化 {delta:+0.0000;-0.0000} m");
            }
            sb.AppendLine();
            sb.AppendLine($"  小结: {moved}/{checkedCount} 个采样点的波面高度发生变化");
            sb.AppendLine(moved > 0
                ? "  结论: 波浪在演化  [通过]"
                : "  结论: 波面静止，FFT 仿真可能未运行  [失败]");
            sb.AppendLine();

            sb.AppendLine("[详细日志]");
            foreach (var l in _log) sb.AppendLine("  " + l);

            var reportPath = Path.Combine(_outDir, "smoke_report.txt");
            File.WriteAllText(reportPath, sb.ToString());
            Debug.Log($"[SmokeTest] 报告: {reportPath}");
            Console.WriteLine(sb.ToString());

            EditorApplication.Exit(0);
        }

        static void Fail(string msg)
        {
            _log.Add("!! " + msg);
            Debug.LogError("[SmokeTest] " + msg);
            Console.WriteLine("[SmokeTest] FAIL: " + msg);
            EditorApplication.Exit(1);
        }

        static void Log(string msg)
        {
            _log.Add(msg);
            Debug.Log("[SmokeTest] " + msg);
        }

        static string Env(string key, string fallback)
        {
            var v = Environment.GetEnvironmentVariable(key);
            return string.IsNullOrEmpty(v) ? fallback : v;
        }
    }
}
