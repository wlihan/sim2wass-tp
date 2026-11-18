// 固定世界点虚拟浮标
//
// 为什么需要它：
//   论文 B 的 Stage II 是用「浮标垂荡时序」算 Hs（时域过零法 + 频域谱矩法）。
//   工程里原有的 TruthGridSampler 采的是**船体水平坐标系**下的波面网格，
//   船一前进，同一个网格下标就变成"随船移动的探针"，测到的不是欧拉测点的时间序列；
//   短记录（几十帧）下这会让 Hs 明显偏低（实测空间真值 1.75 m，网格时序只有 0.84 m）。
//   这里补一组固定在**世界坐标**里的浮标点：记录开始时按船的位置锚定，
//   之后船开走、浮标不动，得到干净的定点垂荡时序，可以直接喂给论文的两种标注法。
//
// 两个必须知道的约束：
//   1) 查询是异步双缓冲的（与 Crest 的 Query() 语义一致）：
//      本帧提交的查询，结果要下一帧才能取回。调用方必须按这个关系配对。
//   2) Crest 的碰撞查询域是围绕视点相机的有限区域（本场景约 ±250 m）。
//      船开太远，固定浮标会飘出可查询范围，读数不再可信。
//      记录器会记录「浮标到船的距离」，超过阈值时给出警告。

using System;
using System.Collections.Generic;
using Crest;
using UnityEngine;

namespace Sim2Wass
{
    [DisallowMultipleComponent]
    public class FixedBuoySampler : MonoBehaviour
    {
        [Header("布放：二维浮标阵列（用于相位法反演波向）")]
        [Tooltip("沿船头方向的行数")]
        public int Rows = 5;

        [Tooltip("横向的列数")]
        public int Cols = 5;

        [Tooltip("沿船头方向的间距（米）。必须小于目标最小波长的 1/2，否则相位反演会混叠")]
        public float SpacingX = 15f;

        [Tooltip("横向间距（米）")]
        public float SpacingY = 15f;

        [Tooltip("阵列中心相对锚定时刻船体的前向距离（米）。要大于船在整段记录里的航程，" +
                 "避免船穿过阵列、船体扰动污染真值")]
        public float CenterForward = 120f;

        [Tooltip("阵列中心相对船体中线的横向偏移（米）")]
        public float CenterLateral = 0f;

        [Header("查询")]
        [Tooltip("采样高度时忽略的最小波长。0 表示取全部可用细节")]
        public float MinSpatialLength = 0f;

        /// <summary>超出这个距离就认为读数不可信（Crest 查询域约 ±250 m）。</summary>
        public float MaxValidDistance = 200f;

        public ICollProvider Provider { get; private set; }

        /// <summary>各浮标固定的世界坐标（y=0）。</summary>
        public Vector3[] WorldPoints { get; private set; }

        /// <summary>最近一次取回的水面高度（米）。</summary>
        public float[] Heights { get; private set; }

        /// <summary>是否已经取到过有效结果。</summary>
        public bool HasResults { get; private set; }

        /// <summary>成功取回的样本数。</summary>
        public int SampleCount { get; private set; }

        /// <summary>最近一次「浮标到船」的距离（米）。</summary>
        public float LastDistance { get; private set; }

        Vector3[] _queryXZ;
        Vector3[] _disps;
        int _status;
        int _hash;

        public int BuoyCount => WorldPoints != null ? WorldPoints.Length : 0;

        public void Init(Vector3 boatOrigin, Vector3 boatForward)
        {
            var ocean = OceanRenderer.Instance;
            if (ocean == null)
            {
                Debug.LogError("[FixedBuoy] 找不到 OceanRenderer.Instance");
                enabled = false;
                return;
            }
            Provider = ocean.CollisionProvider;
            if (Provider == null)
            {
                Debug.LogError("[FixedBuoy] 找不到 CollisionProvider");
                enabled = false;
                return;
            }

            boatForward.y = 0f;
            if (boatForward.sqrMagnitude < 1e-6f) boatForward = Vector3.forward;
            boatForward.Normalize();
            var right = new Vector3(boatForward.z, 0f, -boatForward.x);   // 左手系下前向的右向

            var rows = Mathf.Max(1, Rows);
            var cols = Mathf.Max(1, Cols);
            var n = rows * cols;
            WorldPoints = new Vector3[n];
            _queryXZ = new Vector3[n];
            _disps = new Vector3[n];
            Heights = new float[n];

            // 规则二维阵列：行沿船头、列沿右舷
            for (var r = 0; r < rows; r++)
            {
                var fx = (r - (rows - 1) * 0.5f) * SpacingX;
                for (var c = 0; c < cols; c++)
                {
                    var fy = (c - (cols - 1) * 0.5f) * SpacingY;
                    var p = boatOrigin + boatForward * (CenterForward + fx)
                                         + right * (CenterLateral + fy);
                    p.y = 0f;                   // 高度查询只用 XZ
                    var i = r * cols + c;
                    WorldPoints[i] = p;
                    _queryXZ[i] = p;
                }
            }

            _hash = GetHashCode();
            SampleCount = 0;
            HasResults = false;

            var maxD = 0f;
            for (var i = 0; i < n; i++)
            {
                maxD = Mathf.Max(maxD, Vector3.Distance(
                    new Vector3(boatOrigin.x, 0f, boatOrigin.z),
                    new Vector3(WorldPoints[i].x, 0f, WorldPoints[i].z)));
            }
            LastDistance = maxD;

            var spanX = (rows - 1) * SpacingX;
            var spanY = (cols - 1) * SpacingY;
            Debug.Log($"[FixedBuoy] 布放 {rows}x{cols} = {n} 个固定世界浮标：" +
                      $"中心前向 {CenterForward} m、横向 {CenterLateral} m；" +
                      $"覆盖 {spanX}x{spanY} m，间距 {SpacingX}x{SpacingY} m");
        }

        /// <summary>
        /// 提交本帧查询并取回**上一帧提交**的结果。返回 true 表示 Heights 已更新。
        /// </summary>
        /// <param name="boatPos">当前船体世界位置（用于范围守卫）</param>
        public bool SubmitAndRetrieve(Vector3 boatPos)
        {
            if (Provider == null || _queryXZ == null) return false;

            _status = Provider.Query(_hash, MinSpatialLength, _queryXZ, _disps, null, null);
            HasResults = Provider.RetrieveSucceeded(_status);
            if (!HasResults) return false;

            var seaLevel = OceanRenderer.Instance != null ? OceanRenderer.Instance.SeaLevel : 0f;
            for (var i = 0; i < Heights.Length; i++) Heights[i] = _disps[i].y + seaLevel;

            var maxD = 0f;
            for (var i = 0; i < WorldPoints.Length; i++)
            {
                maxD = Mathf.Max(maxD, Vector3.Distance(
                    new Vector3(boatPos.x, 0f, boatPos.z),
                    new Vector3(WorldPoints[i].x, 0f, WorldPoints[i].z)));
            }
            LastDistance = maxD;
            SampleCount++;
            return true;
        }
    }
}
