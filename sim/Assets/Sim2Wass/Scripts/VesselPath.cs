// 任意曲线路径（Catmull-Rom）
//
// 设计取舍：没有用 Crest 自带的 Crest.Spline.Spline，也没有引入 Unity Splines 包
// （后者在本工程里并未安装）。自己实现的好处是接口完全可控、便于按弧长匀速求值、
// 且不需要任何额外依赖。编辑方式与它们一致：在路径对象下增删子物体即可。
//
// 注意：按弧长参数化，保证匀速运动（直接按 t 插值会导致曲线密的地方变慢）。

using System.Collections.Generic;
using UnityEngine;

namespace Sim2Wass
{
    [DisallowMultipleComponent]
    public class VesselPath : MonoBehaviour
    {
        [Tooltip("曲线控制点。留空则自动收集全部子物体作为控制点。")]
        public List<Transform> Points = new List<Transform>();

        [Tooltip("是否闭合成环")]
        public bool Closed;

        [Tooltip("弧长采样精度：每段曲线的采样点数")]
        public int SamplesPerSegment = 32;

        // 预先算好的弧长查找表
        readonly List<float> _cumLen = new List<float>();
        int _segCount;
        float _totalLength;
        bool _dirty = true;

        public float TotalLength
        {
            get { EnsureTable(); return _totalLength; }
        }

        void OnValidate() => _dirty = true;

        public void MarkDirty() => _dirty = true;

        void EnsurePoints()
        {
            if (Points != null && Points.Count >= 2) return;
            Points = new List<Transform>();
            foreach (Transform child in transform) Points.Add(child);
        }

        void EnsureTable()
        {
            if (!_dirty) return;
            _dirty = false;

            EnsurePoints();
            _cumLen.Clear();
            _totalLength = 0f;

            if (Points.Count < 2)
            {
                _segCount = 0;
                return;
            }

            _segCount = Closed ? Points.Count : Points.Count - 1;
            _cumLen.Add(0f);

            var prev = EvaluateLocal(0f);
            var steps = Mathf.Max(2, SamplesPerSegment);
            for (var s = 1; s <= _segCount * steps; s++)
            {
                var t = (float)s / (_segCount * steps);
                var cur = EvaluateLocal(t);
                _totalLength += Vector3.Distance(prev, cur);
                _cumLen.Add(_totalLength);
                prev = cur;
            }
        }

        Vector3 PointAt(int i)
        {
            var n = Points.Count;
            if (Closed) return Points[((i % n) + n) % n].position;
            return Points[Mathf.Clamp(i, 0, n - 1)].position;
        }

        /// <summary>t ∈ [0,1] 上按曲线参数求值（非匀速）。</summary>
        public Vector3 EvaluateLocal(float t)
        {
            if (Points.Count < 2) return transform.position;
            t = Mathf.Clamp01(t);

            var scaled = t * _segCount;
            var seg = Mathf.Min(Mathf.FloorToInt(scaled), _segCount - 1);
            var lt = scaled - seg;

            var p0 = PointAt(seg - 1);
            var p1 = PointAt(seg);
            var p2 = PointAt(seg + 1);
            var p3 = PointAt(seg + 2);

            return CatmullRom(p0, p1, p2, p3, lt);
        }

        static Vector3 CatmullRom(Vector3 p0, Vector3 p1, Vector3 p2, Vector3 p3, float t)
        {
            var t2 = t * t;
            var t3 = t2 * t;
            return 0.5f * (
                2f * p1 +
                (-p0 + p2) * t +
                (2f * p0 - 5f * p1 + 4f * p2 - p3) * t2 +
                (-p0 + 3f * p1 - 3f * p2 + p3) * t3);
        }

        /// <summary>按弧长 s（米）求位置。</summary>
        public Vector3 EvaluateByDistance(float s)
        {
            EnsureTable();
            if (_segCount == 0) return transform.position;

            s = Mathf.Clamp(s, 0f, _totalLength);

            // 在查找表里找到 s 落在哪一段
            var steps = _cumLen.Count - 1;
            var lo = 0;
            var hi = steps;
            while (lo < hi - 1)
            {
                var mid = (lo + hi) / 2;
                if (_cumLen[mid] <= s) lo = mid; else hi = mid;
            }

            var segLen = _cumLen[hi] - _cumLen[lo];
            var frac = segLen > 1e-6f ? (s - _cumLen[lo]) / segLen : 0f;
            var t = (lo + frac) / steps;
            return EvaluateLocal(t);
        }

        /// <summary>按弧长 s 求切线（用于确定船头朝向）。</summary>
        public Vector3 TangentByDistance(float s)
        {
            const float ds = 0.5f;
            var a = EvaluateByDistance(s - ds);
            var b = EvaluateByDistance(s + ds);
            var d = b - a;
            return d.sqrMagnitude > 1e-8f ? d.normalized : transform.forward;
        }

        void OnDrawGizmos()
        {
            EnsurePoints();
            if (Points.Count < 2) return;

            _dirty = true;
            EnsureTable();

            Gizmos.color = new Color(1f, 0.6f, 0.1f, 1f);
            var steps = Mathf.Max(32, _segCount * 16);
            var prev = EvaluateLocal(0f);
            for (var i = 1; i <= steps; i++)
            {
                var cur = EvaluateLocal((float)i / steps);
                Gizmos.DrawLine(prev, cur);
                prev = cur;
            }

            Gizmos.color = Color.yellow;
            foreach (var p in Points)
            {
                if (p != null) Gizmos.DrawSphere(p.position, 1.0f);
            }
        }
    }
}
