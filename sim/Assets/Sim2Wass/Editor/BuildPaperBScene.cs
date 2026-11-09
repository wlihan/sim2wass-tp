// 构建论文 B 的场景
//
// 思路：从 Crest 的 BoatDev 演示场景改造，而不是从零搭。
// 原因：Crest 的 Ocean 对象内部组件互相依赖很多（OceanRenderer + 各 LOD 数据 + 着色器全局参数），
// 从零搭容易漏掉关键组件。改造法保留了上游验证过的配置，只剪掉演示用的杂物。
//
// 产出：Assets/Sim2Wass/Scenes/PaperB.unity
//
// 用法：
//   Unity -batchmode -quit -projectPath <proj> \
//     -executeMethod Sim2Wass.EditorTools.BuildPaperBScene.Build

using System;
using System.Collections.Generic;
using System.IO;
using System.Text;
using Sim2Wass;
using UnityEditor;
using UnityEditor.SceneManagement;
using UnityEngine;
using UnityEngine.SceneManagement;

namespace Sim2Wass.EditorTools
{
    public static class BuildPaperBScene
    {
        const string SourceScene = "Assets/Crest/Crest-Examples/BoatDev/Scenes/boat.unity";
        const string TargetScene = "Assets/Sim2Wass/Scenes/PaperB.unity";
        const string SourceWaveSettings = "Assets/Crest/Crest-Examples/Main/Data/SettingsAnimWaves.asset";
        const string TargetWaveSettings = "Assets/Sim2Wass/Data/PaperBSimSettingsAnimatedWaves.asset";

        // 保留的 OceanInputs 子对象：只留 FFT 波浪，其余都是演示用的交互效果
        static readonly HashSet<string> KeepUnderOceanInputs = new HashSet<string>
        {
            "Waves",
        };

        // 保留的 Objects 子对象：只留浮力点驱动的船
        static readonly HashSet<string> KeepUnderObjects = new HashSet<string>
        {
            "BoatProbes",
        };

        static readonly List<string> Removed = new List<string>();

        // 船艏相机安装位姿（BoatProbes 局部坐标）。
        // 依据实测船体几何：+Z 为船头，船体包围盒 z ∈ [-8.0, 8.28]、y ∈ [-1.78, 2.96]，
        // 艏部交互球在 z=+5.44。故把相机放在艏部甲板上方。
        // 俯角默认水平（对应论文 B 的"前视"），这是个可调的设计变量，
        // 会显著影响画面里水面的占比，需要用实拍图来定。
        // 可用环境变量覆盖：SIM2WASS_CAMY / SIM2WASS_CAMZ / SIM2WASS_PITCH
        //
        // 默认值是实拍比对后选定的（见 docs/scene_design.md）：
        //   离水 5 m、位于船中前部、俯角 10°
        // 这个组合下船体完全不遮挡视野，水面占画面约 78%，近场到远场都有可用纹理。
        // 注意俯角是双刃剑：相机与船刚性固连，往下压只会让船体更多地进入画面
        // （实测 8° 时船体占下方 35%，16° 时占 55%）。
        static Vector3 BowCameraLocalPos => new Vector3(
            0f,
            EnvFloat("SIM2WASS_CAMY", 7.5f),
            EnvFloat("SIM2WASS_CAMZ", 3.0f));

        static readonly float BowCameraYawDeg = 0f;   // 相对船头方向的偏转
        // 正值 = 镜头朝下（由 CameraRig 施加，勿与支架旋转重复）。
        static float BowCameraPitchDeg => EnvFloat("SIM2WASS_PITCH", 32f);

        static float EnvFloat(string key, float fallback)
        {
            var v = Environment.GetEnvironmentVariable(key);
            return float.TryParse(v, out var f) ? f : fallback;
        }

        public static void Build()
        {
            var log = new StringBuilder();
            try
            {
                log.AppendLine("=== 构建论文 B 场景 ===");

                var scene = EditorSceneManager.OpenScene(SourceScene, OpenSceneMode.Single);
                var root = scene.GetRootGameObjects()[0];
                log.AppendLine($"源场景根对象: {root.name}");

                // 解开 prefab 实例，得到可直接编辑的普通层级
                if (PrefabUtility.IsPartOfPrefabInstance(root))
                {
                    PrefabUtility.UnpackPrefabInstance(root,
                        PrefabUnpackMode.Completely, InteractionMode.AutomatedAction);
                    log.AppendLine("已解开 prefab 实例");
                }

                Prune(root, log);
                var boat = AttachCameraRig(root, log);
                AttachAttitudeRecorder(boat, log);
                ConfigureOceanRenderer(root, boat, log);
                ConfigureWaveQueryLimit(root, log);
                TuneRendering(root, log);
                TuneWaves(root, log);
                var path = BuildVesselPath(root, boat, log);
                ConfigureSpectrum(root, log);
                AttachMotionAndRecorder(boat, path, log);

                Directory.CreateDirectory(Path.GetDirectoryName(TargetScene));
                EditorSceneManager.SaveScene(scene, TargetScene);
                log.AppendLine($"已保存: {TargetScene}");

                log.AppendLine();
                log.AppendLine("删除的对象:");
                foreach (var r in Removed) log.AppendLine("  - " + r);

                var reportPath = "/home/lyh/sim2wass/logs/build_scene.txt";
                Directory.CreateDirectory(Path.GetDirectoryName(reportPath));
                File.WriteAllText(reportPath, log.ToString());

                Debug.Log($"[BuildPaperBScene] 完成，报告: {reportPath}");
                Console.WriteLine(log.ToString());
            }
            catch (Exception e)
            {
                Debug.LogError($"[BuildPaperBScene] 失败: {e}");
                Console.WriteLine(log.ToString());
                Console.WriteLine($"FAIL: {e}");
                EditorApplication.Exit(1);
            }
        }

        static void Prune(GameObject root, StringBuilder log)
        {
            // 演示相机由我们的相机支架取代
            DestroyChild(root, "DemoCamera", log);

            // OceanInputs：只留 FFT 波浪
            PruneChildren(root, "OceanInputs", KeepUnderOceanInputs, log);

            // Objects：只留船
            PruneChildren(root, "Objects", KeepUnderObjects, log);
        }

        static void PruneChildren(GameObject root, string parentName, HashSet<string> keep, StringBuilder log)
        {
            var parent = FindDeep(root.transform, parentName);
            if (parent == null)
            {
                log.AppendLine($"!! 找不到 {parentName}");
                return;
            }

            var toRemove = new List<GameObject>();
            foreach (Transform child in parent)
            {
                if (!keep.Contains(child.name)) toRemove.Add(child.gameObject);
            }

            foreach (var go in toRemove)
            {
                Removed.Add($"{parentName}/{go.name}");
                UnityEngine.Object.DestroyImmediate(go);
            }
        }

        static void DestroyChild(GameObject root, string name, StringBuilder log)
        {
            var t = FindDeep(root.transform, name);
            if (t == null)
            {
                log.AppendLine($"!! 找不到 {name}（可能已不存在）");
                return;
            }
            Removed.Add(t.name);
            UnityEngine.Object.DestroyImmediate(t.gameObject);
        }

        static GameObject AttachCameraRig(GameObject root, StringBuilder log)
        {
            var boatT = FindDeep(root.transform, "BoatProbes");
            if (boatT == null)
            {
                throw new InvalidOperationException("找不到 BoatProbes，无法挂载相机支架");
            }

            // 注意：不要用 BoatProbes 自带的 CameraPos —— 那是演示场景的第三人称跟拍机位
            // （实测局部坐标 (0, 8, -16.82)，高出船体 8 m、位于船后 16.8 m），
            // 与论文 B 的"艏部刚性前视相机"完全不是一回事。
            var localPos = BowCameraLocalPos;

            var rigGo = new GameObject("Sim2WassCameraRig");
            rigGo.transform.SetParent(boatT, false);
            rigGo.transform.localPosition = localPos;
            // 支架只负责朝向；俯角由 CameraRig.PitchDeg 单独控制，避免重复施加
            rigGo.transform.localRotation = Quaternion.Euler(0f, BowCameraYawDeg, 0f);

            var rig = rigGo.AddComponent<CameraRig>();
            // 论文原分辨率 2208x1242；可用 SIM2WASS_WIDTH/HEIGHT 等比缩放（保持 FOV）。
            // 定 1920x1080 是为了对齐真实相机常见规格，同时省磁盘和编码时间。
            rig.Model = PinholeCameraModel.PaperB().ScaledTo(
                (int)EnvFloat("SIM2WASS_WIDTH", 2208f),
                (int)EnvFloat("SIM2WASS_HEIGHT", 1242f));
            // 论文 B 是单目；这里默认开双目以支撑条带法立体 WASS 的扩展。
            // 可用 SIM2WASS_BASELINE 覆盖。参考量级：条带法论文用 1.87~2.55 m，基线越长可分辨波长越短。
            // 基线大小直接决定深度分辨率：ΔZ = Z²/(f·B)·Δd。
            // 0.8 m 时可用距离上限仅 12 m，而观测区在 15~105 m，波面起伏（σ=0.18 m）
            // 比一个像素的深度误差（50 m 处 1.65 m）小一个数量级，重建出来全是噪声。
            // 提到 2.0 m 后可用上限约 19.5 m，配合压低观测距离才能得到有效重建。
            rig.Baseline = EnvFloat("SIM2WASS_BASELINE", 2.0f);
            rig.PitchDeg = BowCameraPitchDeg;
            rig.ApplyProjectionMatrix = true;
            rig.CreateRenderTextures = true;
            // 默认输出到屏幕，这样在编辑器里打开场景能直接在 Game 视图看到画面。
            // 记录模式导出时由 ExportController 调 BeginOffscreenCapture() 切到 RenderTexture。
            rig.RenderToScreen = true;
            rig.EnsureCameras();

            log.AppendLine($"相机支架: 挂在 {boatT.name} 下，局部位置 {localPos}，" +
                           $"偏航 {BowCameraYawDeg}°，俯角 {BowCameraPitchDeg}°");
            log.AppendLine($"相机模型: {rig.Model}");
            log.AppendLine($"  → 水平视场角 {rig.Model.HorizontalFovDeg:F3}°，垂直视场角 {rig.Model.VerticalFovDeg:F3}°");
            log.AppendLine($"  → 基线 {rig.Baseline} m（0 表示单目）");

            var camPosRef = FindDeep(boatT, "CameraPos");
            if (camPosRef != null) UnityEngine.Object.DestroyImmediate(camPosRef.gameObject);

            return boatT.gameObject;
        }

        static void ConfigureOceanRenderer(GameObject root, GameObject boat, StringBuilder log)
        {
            var oceanT = FindDeep(root.transform, "Ocean");
            if (oceanT == null)
            {
                log.AppendLine("!! 找不到 Ocean 对象");
                return;
            }

            var ocean = oceanT.GetComponent<Crest.OceanRenderer>();
            if (ocean == null)
            {
                log.AppendLine("!! Ocean 上没有 OceanRenderer");
                return;
            }

            // Crest 默认 _followSceneCamera = true，在编辑器里会让海面围绕"场景视图相机"生成，
            // 导致 Game 视图（我们的 cam0）看不到水。这个分支被 !EditorApplication.isPlaying
            // 保护，所以只在编辑模式发作，播放模式正常，非常隐蔽。
            // 关掉它，让海面始终跟随我们指定的相机。
            var so = new SerializedObject(ocean);
            var followSceneCam = so.FindProperty("_followSceneCamera");
            if (followSceneCam != null)
            {
                followSceneCam.boolValue = false;
                so.ApplyModifiedPropertiesWithoutUndo();
                log.AppendLine("OceanRenderer._followSceneCamera = false（不再跟随编辑器场景视图相机）");
            }

            // 显式绑定视点相机，不依赖 Camera.main 的标签查找
            var rig = boat.GetComponentInChildren<CameraRig>();
            if (rig != null && rig.Cam0 != null)
            {
                ocean.ViewCamera = rig.Cam0;
                ocean.Viewpoint = rig.Cam0.transform;
                log.AppendLine($"OceanRenderer 视点相机已显式绑定到 {rig.Cam0.name}");
            }
        }

        static void AttachAttitudeRecorder(GameObject boat, StringBuilder log)
        {
            var recorder = boat.GetComponent<AttitudeRecorder>();
            if (recorder == null) recorder = boat.AddComponent<AttitudeRecorder>();
            recorder.Subject = boat.transform;
            recorder.LogEveryFrame = true;
            recorder.Capacity = 200000;
            log.AppendLine($"姿态记录器: 挂在 {boat.name}");
        }

        /// <summary>
        /// 60x60 真值网格占 3600 个查询点，浮标阵列和船体浮力还要占用余量，
        /// Crest 默认 4096 会触发环形查询缓冲耗尽。为该场景单独复制一份波面设置，
        /// 把上限提高到 8192，且不修改 Crest 示例工程的共享资源。
        /// </summary>
        static void ConfigureWaveQueryLimit(GameObject root, StringBuilder log)
        {
            var oceanT = FindDeep(root.transform, "Ocean");
            var ocean = oceanT != null ? oceanT.GetComponent<Crest.OceanRenderer>() : null;
            if (ocean == null)
            {
                log.AppendLine("!! 波面查询上限: 找不到 OceanRenderer");
                return;
            }

            if (AssetDatabase.LoadAssetAtPath<UnityEngine.Object>(TargetWaveSettings) == null)
            {
                if (!AssetDatabase.CopyAsset(SourceWaveSettings, TargetWaveSettings))
                {
                    log.AppendLine($"!! 无法复制波面查询设置: {SourceWaveSettings}");
                    return;
                }
            }
            AssetDatabase.ImportAsset(TargetWaveSettings, ImportAssetOptions.ForceSynchronousImport);
            var settings = AssetDatabase.LoadAssetAtPath<Crest.SimSettingsAnimatedWaves>(TargetWaveSettings);
            if (settings == null)
            {
                log.AppendLine($"!! 无法加载波面查询设置: {TargetWaveSettings}");
                return;
            }

            var maxQueries = Mathf.Max(4096, (int)EnvFloat("SIM2WASS_MAX_QUERY_COUNT", 8192f));
            var settingsSo = new SerializedObject(settings);
            var maxQueryProp = settingsSo.FindProperty("_maxQueryCount");
            if (maxQueryProp != null)
            {
                maxQueryProp.intValue = maxQueries;
                settingsSo.ApplyModifiedPropertiesWithoutUndo();
                EditorUtility.SetDirty(settings);
            }

            var oceanSo = new SerializedObject(ocean);
            var settingsProp = oceanSo.FindProperty("_simSettingsAnimatedWaves");
            if (settingsProp != null)
            {
                settingsProp.objectReferenceValue = settings;
                oceanSo.ApplyModifiedPropertiesWithoutUndo();
            }

            AssetDatabase.SaveAssets();
            log.AppendLine($"波面查询上限: {maxQueries}（网格 3600 + 浮标/船体余量）");
        }

        /// <summary>
        /// 调整成像，让海面有足够的可匹配纹理。
        ///
        /// 背景：把仿真图送进 WASS 后，SGBM 输出的是纯噪声、点云碎裂、平面拟合失败。
        /// 原因是渲染出的海面过于平滑——深蓝水面转灰度后是一片没有高频变化的中灰，
        /// 同时低太阳高度角（演示场景是 9°）把镜面反射全挤在地平线附近，形成过曝白带。
        /// SGBM 是块匹配，窗口内必须有可区分的明暗变化，平滑渐变给不出。
        ///
        /// 对策：
        ///  1) 大幅提高海面材质的细节法线强度（_NormalsStrength），让表面出现丰富的高频明暗；
        ///  2) 提高法线贴图的重复频率（_NormalsScale），把细节做细；
        ///  3) 抬高太阳高度角，把镜面反射从地平线附近铺开，消除过曝白带。
        /// </summary>
        static void TuneRendering(GameObject root, StringBuilder log)
        {
            var oceanT = FindDeep(root.transform, "Ocean");
            var ocean = oceanT != null ? oceanT.GetComponent<Crest.OceanRenderer>() : null;
            var mat = ocean != null ? ocean.OceanMaterial : null;

            if (mat != null)
            {
                var normStrength = EnvFloat("SIM2WASS_NORM_STRENGTH", 1.5f);
                var normScale = EnvFloat("SIM2WASS_NORM_SCALE", 80f);

                if (mat.HasProperty("_NormalsStrength")) mat.SetFloat("_NormalsStrength", normStrength);
                if (mat.HasProperty("_NormalsScale")) mat.SetFloat("_NormalsScale", normScale);
                if (mat.HasProperty("_NormalsStrengthOverall")) mat.SetFloat("_NormalsStrengthOverall", 1.0f);
                UnityEditor.EditorUtility.SetDirty(mat);

                log.AppendLine($"成像调优: 海面材质 {mat.name}  _NormalsStrength={normStrength}  _NormalsScale={normScale}");
            }
            else
            {
                log.AppendLine("!! 成像调优: 找不到海面材质");
            }

            var sunT = FindDeep(root.transform, "Sun");
            var light = sunT != null ? sunT.GetComponent<Light>() : null;
            if (light != null)
            {
                var elev = EnvFloat("SIM2WASS_SUN_ELEV", 45f);
                var azim = EnvFloat("SIM2WASS_SUN_AZIM", 289f);
                light.transform.rotation = Quaternion.Euler(elev, azim, 0f);
                UnityEditor.EditorUtility.SetDirty(light);
                log.AppendLine($"成像调优: 太阳高度角 {elev}° 方位 {azim}°（原为 9°）");
            }
        }

        /// <summary>
        /// 海况参数：风速与浪向。
        ///
        /// Crest 的波浪组件挂在 OceanInputs/Waves 上，风级决定波谱的能量注入，
        /// 所以风速是控制"海况"最直接的旋钮（浪高随它单调变化）。
        /// 组件默认跟随 OceanRenderer 的全局风速（本工程 = 150 km/h），这里改成
        /// 组件级覆盖，这样风速就能和其他参数一样从配置文件里给。
        /// 默认值 150 与原全局值一致 —— 不改参数时海况与之前完全相同。
        ///
        /// 用 SerializedObject 而不是直接改字段：Crest 各版本里这个组件可能是
        /// ShapeWaves / ShapeFFT / ShapeGerstnerBatched，字段名却一致；这样写既不依赖
        /// 具体类型，也不会因为某个子类没有该字段而编译不过。
        /// </summary>
        /// <summary>
        /// 按目标谱峰周期重塑 FFT 波谱。
        ///
        /// 背景：BoatDev 默认谱资产的能量峰锁在 λ=32 m（Tp≈4.5 s），风速只能把峰往更短推，
        /// 永远到不了论文关注的 5~9 s。这里新建我们自己的谱资产，用「对数波长上的高斯」
        /// 按目标 Tp 设置峰值波长：λ_p = g·Tp²/(2π)。
        /// 风速保持高值让 PM 风项几乎不移动峰位，振幅由 _weight 单独控制。
        /// </summary>
        static void ConfigureSpectrum(GameObject root, StringBuilder log)
        {
            var wavesT = FindDeep(root.transform, "Waves");
            if (wavesT == null) { log.AppendLine("!! 谱形: 找不到 Waves"); return; }

            const string dstDir = "Assets/Sim2Wass/Data";
            const string dstPath = dstDir + "/PaperBSpectrum.asset";
            if (!AssetDatabase.IsValidFolder(dstDir))
                AssetDatabase.CreateFolder("Assets/Sim2Wass", "Data");

            var spec = AssetDatabase.LoadAssetAtPath<Crest.OceanWaveSpectrum>(dstPath);
            if (spec == null)
            {
                spec = ScriptableObject.CreateInstance<Crest.OceanWaveSpectrum>();
                spec.name = "PaperBSpectrum";
                AssetDatabase.CreateAsset(spec, dstPath);
            }

            float tp = Mathf.Max(1f, EnvFloat("SIM2WASS_TP", 6f));
            double lambda = 9.81 * tp * tp / (2.0 * Math.PI);
            double center = Math.Log(lambda, 2.0) + 4.0;   // SMALLEST_WL_POW_2 = -4

            // BoatDev 原始谱（对数功率，14 个八度，λ=2^-4..2^9 m）。
            // 它峰在八度 9（λ=32 m），但短波端能量很足，这正是 Hs 纹理线索的来源。
            // 我们不再用窄高斯（会把短波削掉、水面变平滑），而是整条谱平移，
            // 让峰移到目标 Tp 对应的波长，同时保留宽带纹理。
            float[] basePower =
            {
                -7.39794f, -7.39794f, -6.598513f, -6.1406407f, -4.8268056f, -4.3421416f,
                -3.232016f, -2.909008f, -2.7731915f, -2.4056463f, -2.5869184f, -4.421911f,
                -7.39794f, -7.39794f,
            };
            const float basePeakOctave = 9f;
            float shift = (float)center - basePeakOctave;

            var so = new SerializedObject(spec);
            var arr = so.FindProperty("_powerLog");
            if (arr == null || !arr.isArray)
            {
                log.AppendLine("!! 谱形: 找不到 _powerLog 数组");
                return;
            }
            for (var i = 0; i < arr.arraySize; i++)
            {
                float src = i - shift;
                int i0 = Mathf.FloorToInt(src);
                int i1 = i0 + 1;
                float t = src - i0;
                float p0 = basePower[Mathf.Clamp(i0, 0, basePower.Length - 1)];
                float p1 = basePower[Mathf.Clamp(i1, 0, basePower.Length - 1)];
                arr.GetArrayElementAtIndex(i).floatValue = Mathf.Lerp(p0, p1, t);
            }
            var randomSeed = (int)EnvFloat("SIM2WASS_SEED", 0f);
            var seedProp = so.FindProperty("_randomSeed");
            if (seedProp != null) seedProp.intValue = randomSeed;
            so.ApplyModifiedPropertiesWithoutUndo();
            EditorUtility.SetDirty(spec);

            // 赋给 Waves 上所有带 _spectrum 字段的组件（ShapeFFT）
            var assigned = 0;
            foreach (var mb in wavesT.GetComponents<MonoBehaviour>())
            {
                if (mb == null) continue;
                var wso = new SerializedObject(mb);
                var sp = wso.FindProperty("_spectrum");
                if (sp == null) continue;
                sp.objectReferenceValue = spec;
                wso.ApplyModifiedPropertiesWithoutUndo();
                assigned++;
            }
            AssetDatabase.SaveAssets();

            log.AppendLine($"谱形: 目标 Tp={tp:F2}s -> λ_p={lambda:F1}m " +
                           $"(八度中心 {center:F2}, 平移 {shift:+0.00;-0.00} octave，保留宽带纹理), " +
                           $"随机种子 {randomSeed}, " +
                           $"已赋给 {assigned} 个组件");
        }

        static void TuneWaves(GameObject root, StringBuilder log)
        {
            var wavesT = FindDeep(root.transform, "Waves");
            if (wavesT == null)
            {
                log.AppendLine("!! 海况调优: 找不到 OceanInputs/Waves");
                return;
            }

            var windSpeed = Mathf.Clamp(EnvFloat("SIM2WASS_WIND_SPEED", 150f), 0f, 150f);
            var windDir = Mathf.Clamp(EnvFloat("SIM2WASS_WIND_DIR", 0f), -180f, 180f);
            // Crest 的风速上限就是 150 km/h（ShapeWaves 的 Range 写死），
            // 光靠风速覆盖不到论文 0.2~2.5 m 的浪高范围。
            // _weight 是波面位移的直接倍率（Hs 近似线性随它变化），用它把范围拉开。
            var waveWeight = Mathf.Max(0.05f, EnvFloat("SIM2WASS_WAVE_WEIGHT", 1f));

            var applied = 0;
            foreach (var mb in wavesT.GetComponents<MonoBehaviour>())
            {
                if (mb == null) continue;
                var so = new SerializedObject(mb);
                var spd = so.FindProperty("_windSpeed");
                var ovr = so.FindProperty("_overrideGlobalWindSpeed");
                if (spd == null || ovr == null) continue;

                ovr.boolValue = true;
                spd.floatValue = windSpeed;

                var dir = so.FindProperty("_waveDirectionHeadingAngle");
                var dirOvr = so.FindProperty("_overrideGlobalWindDirection");
                if (dir != null) dir.floatValue = windDir;
                if (dirOvr != null) dirOvr.boolValue = true;

                var weight = so.FindProperty("_weight");
                if (weight != null) weight.floatValue = waveWeight;

                so.ApplyModifiedPropertiesWithoutUndo();
                applied++;
                log.AppendLine($"海况调优: {mb.GetType().Name}  风速 {windSpeed} km/h  浪向 {windDir}°  " +
                               $"波面倍率 _weight={waveWeight}");
            }

            if (applied == 0)
            {
                log.AppendLine("!! 海况调优: Waves 上找不到 _windSpeed/_overrideGlobalWindSpeed，风速未生效");
            }
        }

        /// <summary>构造一条默认的平滑曲线作为船的运动轨迹。</summary>
        static VesselPath BuildVesselPath(GameObject root, GameObject boat, StringBuilder log)
        {
            var pathGo = new GameObject("VesselPath");
            pathGo.transform.SetParent(root.transform, false);
            var path = pathGo.AddComponent<VesselPath>();

            // 以船的初始位置为起点，向前的**缓弧**。
            // 刻意做得很缓（全程航向变化约 27°），因为需求明确要求船不要做回转运动。
            // 这只是默认形状，实际使用中直接拖动 Point 子物体即可改成任意曲线。
            var start = boat.transform.position;
            var offsets = new[]
            {
                new Vector3(0f, 0f, 0f),
                new Vector3(0f, 0f, 60f),
                new Vector3(10f, 0f, 120f),
                new Vector3(30f, 0f, 180f),
                new Vector3(60f, 0f, 240f),
                new Vector3(100f, 0f, 300f),
                new Vector3(150f, 0f, 360f),
            };

            for (var i = 0; i < offsets.Length; i++)
            {
                var p = new GameObject($"Point{i}");
                p.transform.SetParent(pathGo.transform, false);
                p.transform.position = start + offsets[i];
            }

            path.Closed = false;
            path.MarkDirty();

            log.AppendLine($"运动轨迹: {pathGo.name}，{offsets.Length} 个控制点，起点 {start}");
            return path;
        }

        static void AttachMotionAndRecorder(GameObject boat, VesselPath path, StringBuilder log)
        {
            var ctrl = boat.GetComponent<VesselPathController>();
            if (ctrl == null) ctrl = boat.AddComponent<VesselPathController>();
            ctrl.Path = path;
            ctrl.Speed = EnvFloat("SIM2WASS_SPEED", 6f);
            ctrl.Mode = VesselPathController.LoopMode.Once;
            ctrl.FollowPathHeading = true;
            log.AppendLine($"路径跟随: {boat.name}，速度 {ctrl.Speed} m/s");

            var rig = boat.GetComponentInChildren<CameraRig>();
            var attitude = boat.GetComponent<AttitudeRecorder>();

            var recGo = new GameObject("StereoRecorder");
            recGo.transform.SetParent(boat.transform.parent, false);
            var rec = recGo.AddComponent<StereoRecorder>();
            rec.Rig = rig;
            rec.Attitude = attitude;
            rec.PathController = ctrl;

            // 波面真值网格：船体水平坐标系，覆盖船前方一片区域
            var truthGo = new GameObject("TruthGridSampler");
            truthGo.transform.SetParent(recGo.transform, false);
            var truth = truthGo.AddComponent<TruthGridSampler>();
            truth.Nx = (int)EnvFloat("SIM2WASS_TRUTH_NX", 60f);
            truth.Ny = (int)EnvFloat("SIM2WASS_TRUTH_NY", 60f);
            truth.AreaSizeX = EnvFloat("SIM2WASS_TRUTH_SIZEX", 20f);
            truth.AreaSizeY = EnvFloat("SIM2WASS_TRUTH_SIZEY", 20f);
            // 注意：网格起点必须避开船体自身的扰动区。
            // 实测船体上的 SphereWaterInteraction 会把周围 ~10 m 内的水面抬高约 1 m，
            // 且是持续性偏移而非尖峰——真实船舶也如此，但它不是我们要的波浪真值。
            // 相机在 5 m 高、俯角 10°，最近可见水面约 9 m，所以网格从前方 15 m 起算既避开
            // 扰动区，又覆盖相机的有效观测范围。
            // 观测几何改变后，画面覆盖约 7~33 m（相机 7.5 m 高、俯角 32°、垂直视场 36.3°），
            // 真值网格要跟着落在同一区域，否则真值与重建根本不在看同一片水。
            // **必须避开船体自身的扰动区**：船体上的 SphereWaterInteraction 会把周围约 10 m 内的
            // 水面抬高约 1 m，混进来会让真值 Hs 虚高（实测 0.73 -> 1.75 m）。
            // 相机在 7.5 m 高、俯角 32° 时画面覆盖约 6~30 m，所以取前方 15~35 m 这一段。
            truth.CenterForward = EnvFloat("SIM2WASS_TRUTH_FWD", 25f);
            rec.TruthSampler = truth;

            // 定点虚拟浮标：锚定在**世界坐标**里不动，产生干净的欧拉垂荡时序（论文 Stage II）。
            // 真值网格是船体坐标系的，船一移动就变成"移动探针"；浮标补上这一块。
            var buoyGo = new GameObject("FixedBuoySampler");
            buoyGo.transform.SetParent(recGo.transform, false);
            var buoy = buoyGo.AddComponent<FixedBuoySampler>();
            // 5x5=25 个点，15 m 间距 -> 覆盖 60x60 m（约 1~1.5 个波长），用于相位法反演波向。
            // 中心放在船前 120 m：船在 150 s 记录里只走 75 m，不会穿过阵列。
            buoy.Rows = (int)EnvFloat("SIM2WASS_BUOY_ROWS", 7f);
            buoy.Cols = (int)EnvFloat("SIM2WASS_BUOY_COLS", 7f);
            buoy.SpacingX = EnvFloat("SIM2WASS_BUOY_SPACING_X", 12f);
            buoy.SpacingY = EnvFloat("SIM2WASS_BUOY_SPACING_Y", 12f);
            buoy.CenterForward = EnvFloat("SIM2WASS_BUOY_FWD", 140f);
            buoy.CenterLateral = EnvFloat("SIM2WASS_BUOY_LATERAL", 0f);
            buoy.MaxValidDistance = EnvFloat("SIM2WASS_BUOY_MAXDIST", 250f);
            rec.Buoy = buoy;
            log.AppendLine($"定点浮标: {buoy.Rows}x{buoy.Cols} = {buoy.Rows * buoy.Cols} 个，" +
                           $"中心船前 {buoy.CenterForward} m / 横向 {buoy.CenterLateral} m，" +
                           $"间距 {buoy.SpacingX}x{buoy.SpacingY} m");

            rec.RunName = Environment.GetEnvironmentVariable("SIM2WASS_RUNNAME") ?? "paperb_run_000";
            rec.FrameCount = (int)EnvFloat("SIM2WASS_FRAMES", 60f);
            rec.DeltaTime = EnvFloat("SIM2WASS_DT", 0.5f);
            rec.WarmupFrames = (int)EnvFloat("SIM2WASS_WARMUP", 30f);
            rec.WriteCam1 = EnvFloat("SIM2WASS_WRITE_CAM1", 1f) > 0.5f;
            rec.QuitWhenDone = true;
            log.AppendLine($"记录器: {recGo.name}，运行名 {rec.RunName}，" +
                           $"{rec.FrameCount} 帧 @ {1f / rec.DeltaTime:F1} Hz，" +
                           $"{(rec.WriteCam1 ? "双目" : "仅 cam0（单目）")}");
            log.AppendLine($"真值网格: {truth.Nx}x{truth.Ny} = {truth.PointCount} 点，" +
                           $"覆盖 {truth.AreaSizeX}x{truth.AreaSizeY} m，中心在船前 {truth.CenterForward} m");
            if (truth.PointCount > 4000)
            {
                log.AppendLine("  !! 注意：点数超过 Crest 默认批量查询上限 4096，可能触发环形缓冲耗尽");
            }
        }

        static Transform FindDeep(Transform parent, string name)
        {
            if (parent.name == name) return parent;
            for (var i = 0; i < parent.childCount; i++)
            {
                var found = FindDeep(parent.GetChild(i), name);
                if (found != null) return found;
            }
            return null;
        }

        /// <summary>
        /// 校验海面视点绑定：确认编辑模式下海面是围绕我们的相机生成的，
        /// 而不是被编辑器焦点带偏到场景视图相机上。
        /// </summary>
        /// <summary>
        /// 命令行批量导出的入口：打开场景 → 打开记录器的自动启动 → 进入播放模式。
        /// 记录完成后记录器会自行退出编辑器。
        /// </summary>
        public static void RunRecord()
        {
            var scene = EditorSceneManager.OpenScene(TargetScene, OpenSceneMode.Single);
            var root = scene.GetRootGameObjects()[0];

            var rec = FindDeep(root.transform, "StereoRecorder");
            if (rec == null)
            {
                Console.WriteLine("找不到 StereoRecorder");
                EditorApplication.Exit(1);
                return;
            }

            var sr = rec.GetComponent<StereoRecorder>();
            sr.AutoStartOnPlay = true;
            sr.QuitWhenDone = true;

            Console.WriteLine($"[RunRecord] 记录器就绪：运行名={sr.RunName} 帧数={sr.FrameCount} " +
                              $"dt={sr.DeltaTime}s 预热={sr.WarmupFrames}");

            EditorApplication.EnterPlaymode();
        }

        public static void VerifyOceanBinding()
        {
            var log = new StringBuilder();
            var scene = EditorSceneManager.OpenScene(TargetScene, OpenSceneMode.Single);
            var root = scene.GetRootGameObjects()[0];

            var oceanT = FindDeep(root.transform, "Ocean");
            var ocean = oceanT != null ? oceanT.GetComponent<Crest.OceanRenderer>() : null;
            if (ocean == null)
            {
                Console.WriteLine("找不到 OceanRenderer");
                return;
            }

            var so = new SerializedObject(ocean);
            var followProp = so.FindProperty("_followSceneCamera");
            log.AppendLine("=== 海面视点绑定校验 ===");
            log.AppendLine($"_followSceneCamera = {(followProp != null ? followProp.boolValue.ToString() : "?")}");
            log.AppendLine($"ViewCamera       = {(ocean.ViewCamera != null ? ocean.ViewCamera.name : "null")}");
            log.AppendLine($"Viewpoint        = {(ocean.Viewpoint != null ? ocean.Viewpoint.name : "null")}");
            log.AppendLine($"Camera.main      = {(Camera.main != null ? Camera.main.name : "null")}");
            // 注意：SeaLevel 属性内部依赖 OceanRenderer.Instance，
            // 在编辑模式下直接访问组件实例会抛空引用，这里用 try 兜住。
            try
            {
                log.AppendLine($"SeaLevel         = {ocean.SeaLevel}");
            }
            catch (Exception e)
            {
                log.AppendLine($"SeaLevel         = <不可用: {e.GetType().Name}>");
            }
            log.AppendLine();

            var rig = FindDeep(root.transform, "Sim2WassCameraRig");
            var cam0 = rig != null ? rig.GetComponentInChildren<Camera>() : null;
            var camPos = cam0 != null ? cam0.transform.position : Vector3.zero;
            log.AppendLine($"cam0 世界位置 = {camPos}");

            var chunks = Resources.FindObjectsOfTypeAll<Crest.OceanChunkRenderer>();
            log.AppendLine($"海面分块数量 = {chunks.Length}");

            if (chunks.Length > 0)
            {
                var minDist = float.MaxValue;
                var maxDist = 0f;
                foreach (var c in chunks)
                {
                    var d = Vector3.Distance(c.transform.position, camPos);
                    if (d < minDist) minDist = d;
                    if (d > maxDist) maxDist = d;
                }
                log.AppendLine($"分块到 cam0 的距离：最近 {minDist:F1} m，最远 {maxDist:F1} m");

                // 采样点是否落在分块范围内
                var far = 0;
                foreach (var c in chunks)
                {
                    var r = c.GetComponent<Renderer>();
                    if (r == null) continue;
                    if (r.bounds.Contains(camPos + cam0.transform.forward * 50f)) far++;
                }
                log.AppendLine($"cam0 前方 50 m 处的点落在 {far} 个分块包围盒内");
            }

            var reportPath = "/home/lyh/sim2wass/logs/ocean_binding.txt";
            Directory.CreateDirectory(Path.GetDirectoryName(reportPath));
            File.WriteAllText(reportPath, log.ToString());
            Console.WriteLine(log.ToString());
        }

        /// <summary>探测船体几何，用于确定"船艏"在哪。</summary>
        public static void InspectBoat()
        {
            var log = new StringBuilder();
            var scene = EditorSceneManager.OpenScene(TargetScene, OpenSceneMode.Single);
            var root = scene.GetRootGameObjects()[0];
            var boatT = FindDeep(root.transform, "BoatProbes");
            if (boatT == null)
            {
                Console.WriteLine("找不到 BoatProbes");
                return;
            }

            log.AppendLine("=== 船体几何探测 ===");
            log.AppendLine($"BoatProbes 世界位置={boatT.position} 世界旋转={boatT.eulerAngles} 缩放={boatT.lossyScale}");
            log.AppendLine();
            log.AppendLine("子对象局部位置:");
            DumpChildren(boatT, log, "");

            // 局部空间的合并包围盒
            var bounds = ComputeLocalBounds(boatT);
            log.AppendLine();
            log.AppendLine("局部空间包围盒（把子渲染器/碰撞体角点变换到 BoatProbes 局部系）:");
            log.AppendLine($"  中心 = {bounds.center}");
            log.AppendLine($"  尺寸 = {bounds.size}");
            log.AppendLine($"  最小 = {bounds.min}");
            log.AppendLine($"  最大 = {bounds.max}");

            var reportPath = "/home/lyh/sim2wass/logs/boat_geometry.txt";
            Directory.CreateDirectory(Path.GetDirectoryName(reportPath));
            File.WriteAllText(reportPath, log.ToString());
            Console.WriteLine(log.ToString());
        }

        static void DumpChildren(Transform t, StringBuilder log, string indent)
        {
            for (var i = 0; i < t.childCount; i++)
            {
                var c = t.GetChild(i);
                var comps = new StringBuilder();
                foreach (var comp in c.GetComponents<Component>())
                {
                    if (comp != null) comps.Append(comp.GetType().Name).Append(' ');
                }
                log.AppendLine($"{indent}- {c.name}  localPos={c.localPosition}  localRot={c.localEulerAngles}  " +
                               $"localScale={c.localScale}  [{comps.ToString().Trim()}]");
                DumpChildren(c, log, indent + "  ");
            }
        }

        static Bounds ComputeLocalBounds(Transform root)
        {
            var has = false;
            var b = new Bounds();

            foreach (var r in root.GetComponentsInChildren<Renderer>())
            {
                var wb = r.bounds;
                var c = wb.center;
                var e = wb.extents;
                for (var sx = -1; sx <= 1; sx += 2)
                for (var sy = -1; sy <= 1; sy += 2)
                for (var sz = -1; sz <= 1; sz += 2)
                {
                    var worldCorner = c + new Vector3(e.x * sx, e.y * sy, e.z * sz);
                    var localCorner = root.InverseTransformPoint(worldCorner);
                    if (!has) { b = new Bounds(localCorner, Vector3.zero); has = true; }
                    else b.Encapsulate(localCorner);
                }
            }
            return b;
        }
    }
}
