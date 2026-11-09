// 打开 Crest 演示场景，供人在编辑器里直接查看效果。
//
// 用法：
//   Unity -projectPath <proj> -executeMethod Sim2Wass.EditorTools.OpenDemo.Run
//
// 打开后编辑器会保持运行，按播放键即可看到动态海面。

using UnityEditor;
using UnityEditor.SceneManagement;
using UnityEngine;

namespace Sim2Wass.EditorTools
{
    public static class OpenDemo
    {
        const string DefaultScene = "Assets/Crest/Crest-Examples/BoatDev/Scenes/boat.unity";

        public static void Run()
        {
            // 可用 SIM2WASS_SCENE 覆盖，默认打开 Crest 演示场景
            var scenePath = System.Environment.GetEnvironmentVariable("SIM2WASS_SCENE");
            if (string.IsNullOrEmpty(scenePath)) scenePath = DefaultScene;

            var scene = EditorSceneManager.OpenScene(scenePath, OpenSceneMode.Single);
            Debug.Log($"[OpenDemo] 已打开场景: {scene.path}");

            // 顺手选中我们的相机支架；没有就退回选中 Ocean
            foreach (var go in scene.GetRootGameObjects())
            {
                var rig = FindDeep(go.transform, "Sim2WassCameraRig");
                if (rig != null)
                {
                    Selection.activeGameObject = rig.gameObject;
                    SceneView.lastActiveSceneView?.FrameSelected();
                    return;
                }

                var ocean = go.transform.Find("Ocean");
                if (ocean != null)
                {
                    Selection.activeGameObject = ocean.gameObject;
                    SceneView.lastActiveSceneView?.FrameSelected();
                    break;
                }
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
    }
}
