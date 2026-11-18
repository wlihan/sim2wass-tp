// 船载相机支架
//
// 设计成支持 1~N 台相机，通过 baseline 控制：
//   baseline == 0  → 单目（复现论文 B 的船艏前视相机）
//   baseline  > 0  → 双目（为条带法立体 WASS 预留）
// 这样后面在"单目复现"与"双目扩展"之间切换只是改一个参数，不用重写。
//
// 相机光轴沿支架的局部 +Z；正值的 pitchDeg 表示向下俯视。

using UnityEngine;

namespace Sim2Wass
{
    [DisallowMultipleComponent]
    public class CameraRig : MonoBehaviour
    {
        [Header("相机模型")]
        public PinholeCameraModel Model = PinholeCameraModel.PaperB();

        [Header("几何布局")]
        [Tooltip("双目基线（米）。0 表示单目。")]
        public float Baseline = 0f;

        [Tooltip("向下俯角（度），正值表示镜头朝下。0 表示水平前视。")]
        public float PitchDeg = 0f;

        [Header("选项")]
        [Tooltip("用内参矩阵覆盖 Unity 自动算出的投影矩阵（复现真实相机时必须开启）")]
        public bool ApplyProjectionMatrix = true;

        [Tooltip("是否生成与分辨率一致的 RenderTexture（离屏导出用）")]
        public bool CreateRenderTextures = true;

        [Tooltip("true = 相机输出到屏幕，编辑器 Game 视图里可以直接预览；" +
                 "false = 输出到 RenderTexture。注意：带 targetTexture 的相机不往屏幕输出，" +
                 "所以导出模式下 Game 视图会显示 No cameras rendering，属正常。")]
        public bool RenderToScreen = true;

        public Camera Cam0 { get; private set; }
        public Camera Cam1 { get; private set; }

        RenderTexture _rt0;
        RenderTexture _rt1;

        public RenderTexture Rt0 => _rt0;
        public RenderTexture Rt1 => _rt1;

        public bool IsStereo => Baseline > 0f;

        void OnEnable()
        {
            EnsureCameras();
        }

        void OnDisable()
        {
            ReleaseRenderTextures();
        }

        /// <summary>按当前配置创建/更新相机。可重复调用。</summary>
        public void EnsureCameras()
        {
            Cam0 = BuildOrUpdateCamera("cam0", -Baseline * 0.5f, ref _rt0);

            if (IsStereo)
            {
                Cam1 = BuildOrUpdateCamera("cam1", Baseline * 0.5f, ref _rt1);
            }
            else if (Cam1 != null)
            {
                DestroySafely(Cam1.gameObject);
                Cam1 = null;
                ReleaseRenderTexture(ref _rt1);
            }
        }

        Camera BuildOrUpdateCamera(string camName, float localX, ref RenderTexture rt)
        {
            var child = transform.Find(camName);
            GameObject go;
            if (child == null)
            {
                go = new GameObject(camName);
                go.transform.SetParent(transform, false);
            }
            else
            {
                go = child.gameObject;
            }

            go.transform.localPosition = new Vector3(localX, 0f, 0f);
            // 光轴沿 +Z；正值绕 X 轴旋转即为俯视
            go.transform.localRotation = Quaternion.Euler(PitchDeg, 0f, 0f);

            var cam = go.GetComponent<Camera>();
            if (cam == null) cam = go.AddComponent<Camera>();

            // Crest 的 Viewpoint 会回退到 Camera.main，所以 cam0 必须标成 MainCamera，
            // 否则海面细节会围绕错误的相机生成。cam1 不标，避免 Camera.main 取到它。
            go.tag = camName == "cam0" ? "MainCamera" : "Untagged";

            cam.clearFlags = CameraClearFlags.Skybox;
            cam.nearClipPlane = Model.NearPlane;
            cam.farClipPlane = Model.FarPlane;
            cam.aspect = (float)Model.width / Model.height;
            cam.fieldOfView = (float)Model.VerticalFovDeg; // 仅供编辑器显示，真正生效的是投影矩阵
            cam.depth = camName == "cam0" ? 0f : 1f;
            cam.enabled = true;

            if (CreateRenderTextures)
            {
                if (rt == null || rt.width != Model.width || rt.height != Model.height)
                {
                    ReleaseRenderTexture(ref rt);
                    rt = new RenderTexture(Model.width, Model.height, 24, RenderTextureFormat.ARGB32)
                    {
                        name = $"RT_{camName}_{Model.width}x{Model.height}",
                        // 必须开抗锯齿。仿真的泡沫点与镜面高光是亚像素级细结构，
                        // antiAliasing=1（关闭）会产生混叠：左右两台相机的亚像素采样相位不同，
                        // 混叠图案对不上，于是图像"看起来有高频纹理"但左右图不相关，
                        // 直接摧毁立体匹配（实测 SGBM 输出像素级噪声、连通域碎成几千块）。
                        // 真实相机有镜头光学低通，不会出现这种伪纹理。
                        antiAliasing = 4,
                        useMipMap = false,
                    };
                    rt.Create();
                }
            }
            else
            {
                ReleaseRenderTexture(ref rt);
            }

            cam.targetTexture = (CreateRenderTextures && !RenderToScreen) ? rt : null;

            ApplyProjection(cam);
            return cam;
        }

        /// <summary>切到离屏导出：相机渲染到 RenderTexture。</summary>
        public void BeginOffscreenCapture()
        {
            RenderToScreen = false;
            if (Cam0 != null && _rt0 != null) Cam0.targetTexture = _rt0;
            if (Cam1 != null && _rt1 != null) Cam1.targetTexture = _rt1;
            ApplyProjection();
        }

        /// <summary>切回屏幕输出，便于在编辑器里预览。</summary>
        public void EndOffscreenCapture()
        {
            RenderToScreen = true;
            if (Cam0 != null) Cam0.targetTexture = null;
            if (Cam1 != null) Cam1.targetTexture = null;
            ApplyProjection();
        }

        /// <summary>
        /// 应用内参投影矩阵。
        /// 注意：Unity 在 fov/aspect 变化时会重算投影矩阵，所以要覆盖回我们的值。
        /// </summary>
        public void ApplyProjection(Camera cam)
        {
            if (cam == null) return;

            if (ApplyProjectionMatrix)
            {
                cam.projectionMatrix = Model.ToProjectionMatrix();
            }
            else
            {
                cam.ResetProjectionMatrix();
            }
        }

        public void ApplyProjection()
        {
            ApplyProjection(Cam0);
            ApplyProjection(Cam1);
        }

        void LateUpdate()
        {
            // 若 Game 视图尺寸变化导致 Unity 重算投影矩阵，这里把它覆盖回来
            if (ApplyProjectionMatrix)
            {
                ApplyProjection(Cam0);
                ApplyProjection(Cam1);
            }
        }

        void ReleaseRenderTextures()
        {
            ReleaseRenderTexture(ref _rt0);
            ReleaseRenderTexture(ref _rt1);
        }

        static void ReleaseRenderTexture(ref RenderTexture rt)
        {
            if (rt == null) return;
            if (rt.IsCreated()) rt.Release();
            DestroySafely(rt);
            rt = null;
        }

        static void DestroySafely(Object o)
        {
            if (o == null) return;
            if (Application.isPlaying) Destroy(o);
            else DestroyImmediate(o);
        }
    }
}
