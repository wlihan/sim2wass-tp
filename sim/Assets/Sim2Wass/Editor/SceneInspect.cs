// 场景结构探测工具
//
// 用途：在批处理模式下打开指定场景，导出完整的层级结构与组件清单。
// 为什么需要它：Crest 示例场景的内容嵌套在多层 prefab 中，直接读 YAML 不可靠，
// 让 Unity 自己报告才是权威结果。
//
// 用法：
//   Unity -batchmode -quit -projectPath <proj> \
//     -executeMethod Sim2Wass.EditorTools.SceneInspect.Inspect \
//     -logFile <log>
//
// 可用环境变量覆盖默认值：
//   SIM2WASS_SCENE  场景路径（项目相对路径，默认 BoatDev 的 boat.unity）
//   SIM2WASS_OUT    输出文本文件路径

using System;
using System.IO;
using System.Text;
using UnityEditor;
using UnityEditor.SceneManagement;
using UnityEngine;
using UnityEngine.SceneManagement;

namespace Sim2Wass.EditorTools
{
    public static class SceneInspect
    {
        const string DefaultScene = "Assets/Crest/Crest-Examples/BoatDev/Scenes/boat.unity";

        public static void Inspect()
        {
            var scenePath = Env("SIM2WASS_SCENE", DefaultScene);
            var outPath = Env("SIM2WASS_OUT", "/home/lyh/sim2wass/logs/scene_inspect.txt");

            var sb = new StringBuilder();
            sb.AppendLine($"# 场景探测报告");
            sb.AppendLine($"场景: {scenePath}");
            sb.AppendLine($"时间: {DateTime.Now:yyyy-MM-dd HH:mm:ss}");
            sb.AppendLine();

            try
            {
                var scene = EditorSceneManager.OpenScene(scenePath, OpenSceneMode.Single);
                sb.AppendLine($"打开成功: {scene.name}  (isLoaded={scene.isLoaded}, rootCount={scene.rootCount})");
                sb.AppendLine();

                sb.AppendLine("## 层级结构");
                DumpHierarchy(scene, sb);
                sb.AppendLine();

                sb.AppendLine("## 关键组件定位");
                DumpKeyComponents(sb);
            }
            catch (Exception e)
            {
                sb.AppendLine($"!! 失败: {e.GetType().Name}: {e.Message}");
                sb.AppendLine(e.StackTrace);
            }

            Directory.CreateDirectory(Path.GetDirectoryName(outPath));
            File.WriteAllText(outPath, sb.ToString());

            Debug.Log($"[SceneInspect] 报告已写入 {outPath}");
            Console.WriteLine(sb.ToString());
        }

        static void DumpHierarchy(Scene scene, StringBuilder sb)
        {
            foreach (var root in scene.GetRootGameObjects())
            {
                DumpObject(root.transform, sb, 0);
            }
        }

        static void DumpObject(Transform t, StringBuilder sb, int depth)
        {
            var indent = new string(' ', depth * 2);
            var comps = t.GetComponents<Component>();
            var compNames = new StringBuilder();
            foreach (var c in comps)
            {
                if (c == null) { compNames.Append("<missing> "); continue; }
                compNames.Append(c.GetType().Name).Append(' ');
            }

            sb.AppendLine($"{indent}- {t.name}  [{compNames.ToString().Trim()}]");

            foreach (Transform child in t)
            {
                DumpObject(child, sb, depth + 1);
            }
        }

        static void DumpKeyComponents(StringBuilder sb)
        {
            // OceanRenderer
            var oceanType = FindType("Crest.OceanRenderer");
            if (oceanType == null)
            {
                sb.AppendLine("OceanRenderer: 类型未找到（Crest 程序集引用失败？）");
            }
            else
            {
                var all = UnityEngine.Object.FindObjectsOfType(oceanType, true);
                sb.AppendLine($"OceanRenderer: 找到 {all.Length} 个");
                foreach (var o in all)
                {
                    var go = ((Component)o).gameObject;
                    sb.AppendLine($"    - {go.name}  active={go.activeInHierarchy}");
                }
            }

            // 相机
            var cams = UnityEngine.Object.FindObjectsOfType<Camera>(true);
            sb.AppendLine($"Camera: 找到 {cams.Length} 个");
            foreach (var c in cams)
            {
                sb.AppendLine($"    - {c.name}  enabled={c.enabled}  pos={c.transform.position}  " +
                              $"fov={c.fieldOfView}  depth={c.depth}  target={c.targetTexture}");
            }

            // 光源
            var lights = UnityEngine.Object.FindObjectsOfType<Light>(true);
            sb.AppendLine($"Light: 找到 {lights.Length} 个");
            foreach (var l in lights)
            {
                sb.AppendLine($"    - {l.name}  type={l.type}  intensity={l.intensity}  rot={l.transform.eulerAngles}");
            }

            // RenderTexture 采样辅助
            sb.AppendLine();
            sb.AppendLine("## Crest 关键类型可用性");
            foreach (var n in new[]
                     {
                         "Crest.OceanRenderer",
                         "Crest.SampleHeightHelper",
                         "Crest.ICollProvider",
                         "Crest.WaveSpectrum",
                     })
            {
                sb.AppendLine($"    {n}: {(FindType(n) != null ? "OK" : "缺失")}");
            }
        }

        static Type FindType(string fullName)
        {
            foreach (var asm in AppDomain.CurrentDomain.GetAssemblies())
            {
                var t = asm.GetType(fullName, false);
                if (t != null) return t;
            }
            return null;
        }

        static string Env(string key, string fallback)
        {
            var v = Environment.GetEnvironmentVariable(key);
            return string.IsNullOrEmpty(v) ? fallback : v;
        }
    }
}
