// 波面真值网格采样
//
// 用 Crest 的批量查询接口在网络化的规则网格上采样波面高度，作为 WASS 重建结果的对比真值。
//
// 两个必须知道的约束：
//
// 1) 批量查询上限。Crest 的 QueryBase 默认 MAX_QUERY_COUNT_DEFAULT = 4096，
//    而且船体浮力（BoatProbes）自己也会占用查询名额，所以网格点数必须留出余量，
//    这里默认 60x60 = 3600。想提高分辨率就得调大
//    SimSettingsAnimatedWaves 的 MaxQueryCount（注意查询缓冲在初始化时就分配好了，
//    必须在进入播放前改好）。
//
// 2) 查询是异步双缓冲的。Query() 在提交本帧查询点的同时，返回的是**上一帧提交**所对应的结果。
//    因此结果的配对关系是：本帧拿到的数据，对应上一帧提交的网格点与上一帧的波面。
//    调用方必须按这个关系去配对图像，否则真值与图像会错开一帧。

using Crest;
using UnityEngine;

namespace Sim2Wass
{
    [DisallowMultipleComponent]
    public class TruthGridSampler : MonoBehaviour
    {
        [Header("网格（船体水平坐标系，X 前 Y 右，单位米）")]
        public int Nx = 60;
        public int Ny = 60;

        [Tooltip("网格覆盖范围（米）")]
        public float AreaSizeX = 90f;
        public float AreaSizeY = 90f;

        [Tooltip("网格中心相对船体前向的偏移（米）")]
        public float CenterForward = 45f;

        [Tooltip("网格中心相对船体右向的偏移（米）")]
        public float CenterLateral = 0f;

        [Header("采样")]
        [Tooltip("采样高度时忽略的最小波长。0 表示取全部可用细节")]
        public float MinSpatialLength = 0f;

        public ICollProvider Provider { get; private set; }

        Vector3[] _points;
        Vector3[] _disps;
        float[] _heights;
        int _status;
        bool _submitted;

        public int PointCount => Nx * Ny;
        public float[] Heights => _heights;

        /// <summary>网格在船体坐标系下的 X 坐标（前向），形状 (Ny, Nx)。</summary>
        public float[,] GridX { get; private set; }

        /// <summary>网格在船体坐标系下的 Y 坐标（右向），形状 (Ny, Nx)。</summary>
        public float[,] GridY { get; private set; }

        public void Init()
        {
            var ocean = OceanRenderer.Instance;
            if (ocean == null)
            {
                Debug.LogError("[TruthGridSampler] OceanRenderer.Instance 为空");
                enabled = false;
                return;
            }

            Provider = ocean.CollisionProvider;
            if (Provider == null)
            {
                Debug.LogError("[TruthGridSampler] CollisionProvider 为空");
                enabled = false;
                return;
            }

            var n = PointCount;
            _points = new Vector3[n];
            _disps = new Vector3[n];
            _heights = new float[n];

            // 预先算好船体坐标系下的网格坐标
            GridX = new float[Ny, Nx];
            GridY = new float[Ny, Nx];
            for (var j = 0; j < Ny; j++)
            {
                var fy = Ny > 1 ? (float)j / (Ny - 1) - 0.5f : 0f;
                for (var i = 0; i < Nx; i++)
                {
                    var fx = Nx > 1 ? (float)i / (Nx - 1) - 0.5f : 0f;
                    GridX[j, i] = CenterForward + fx * AreaSizeX;
                    GridY[j, i] = CenterLateral + fy * AreaSizeY;
                }
            }

            if (n > 4000)
            {
                Debug.LogWarning($"[TruthGridSampler] 网格点数 {n} 偏大，" +
                                 "Crest 默认批量查询上限是 4096，且船体浮力也会占用名额，可能触发环形缓冲耗尽。");
            }
        }

        /// <summary>
        /// 提交本帧的采样。返回 true 表示本次调用同时取到了**上一帧提交**所对应的结果，
        /// 结果已写入 Heights。
        /// </summary>
        /// <param name="origin">船体水平位置（网格坐标的原点）</param>
        /// <param name="forward">船体水平前向（会被投影到水平面并归一化）</param>
        public bool SubmitAndRetrieve(Vector3 origin, Vector3 forward)
        {
            if (Provider == null) return false;

            forward.y = 0f;
            if (forward.sqrMagnitude < 1e-6f) forward = Vector3.forward;
            forward.Normalize();
            var right = new Vector3(forward.z, 0f, -forward.x); // Unity 左手系下前向的右向

            var k = 0;
            for (var j = 0; j < Ny; j++)
            {
                for (var i = 0; i < Nx; i++)
                {
                    var gx = GridX[j, i];
                    var gy = GridY[j, i];
                    var p = origin + forward * gx + right * gy;
                    p.y = 0f; // 高度查询只用到 XZ
                    _points[k++] = p;
                }
            }

            // Query() 提交本帧查询点，同时尝试取回上一帧提交的结果
            _status = Provider.Query(GetHashCode(), MinSpatialLength, _points, _disps, null, null);
            _submitted = true;

            if (!Provider.RetrieveSucceeded(_status)) return false;

            var seaLevel = OceanRenderer.Instance != null ? OceanRenderer.Instance.SeaLevel : 0f;
            for (var i = 0; i < _heights.Length; i++) _heights[i] = _disps[i].y + seaLevel;
            return true;
        }

        public bool HasPendingSubmission => _submitted;
    }
}
