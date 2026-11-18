// 针孔相机模型：把 OpenCV 风格的内参转成 Unity 的投影矩阵
//
// 坐标系约定的差异（最容易埋雷的地方）：
//   OpenCV：原点在图像左上角，u 向右，v 向下
//   Unity ：视口原点在左下角，x 向右，y 向上
// 因此 cx 不用变（两者都以左边缘为基准），但 **cy 必须翻转**：cy_unity = height - cy_opencv。

using System;
using UnityEngine;

namespace Sim2Wass
{
    [Serializable]
    public class PinholeCameraModel
    {
        public int width = 2208;
        public int height = 1242;

        public double fx = 1896.741;
        public double fy = 1893.687;
        public double cx = 1112.940;
        public double cy = 622.896;

        // OpenCV 畸变系数顺序：k1 k2 p1 p2 k3。全零表示无畸变。
        public double[] distortion = new double[5];

        public float NearPlane = 0.3f;
        public float FarPlane = 20000f;

        /// <summary>水平视场角（度）。</summary>
        public double HorizontalFovDeg => 2.0 * Math.Atan(width / (2.0 * fx)) * Mathf.Rad2Deg;

        /// <summary>垂直视场角（度）。</summary>
        public double VerticalFovDeg => 2.0 * Math.Atan(height / (2.0 * fy)) * Mathf.Rad2Deg;

        /// <summary>论文 B 的采集相机参数。</summary>
        public static PinholeCameraModel PaperB() => new PinholeCameraModel
        {
            width = 2208,
            height = 1242,
            fx = 1896.741,
            fy = 1893.687,
            cx = 1112.940,
            cy = 622.896,
            distortion = new double[5],
        };

        /// <summary>
        /// 等比缩放到目标分辨率，**视场角保持不变**。
        /// 用于把论文原分辨率(2208x1242)改成真实相机常见的 1920x1080：
        /// 只要宽高比一致，fx/fy/cx/cy 同比缩放即可，投影几何完全等价。
        /// </summary>
        public PinholeCameraModel ScaledTo(int newWidth, int newHeight)
        {
            if (newWidth <= 0 || newHeight <= 0)
                throw new System.ArgumentException("分辨率必须为正");
            int bw = width, bh = height;
            double sx = (double)newWidth / bw;
            double sy = (double)newHeight / bh;
            return new PinholeCameraModel
            {
                width = newWidth,
                height = newHeight,
                fx = fx * sx,
                fy = fy * sy,
                cx = cx * sx,
                cy = cy * sy,
                distortion = (double[])distortion.Clone(),
                NearPlane = NearPlane,
                FarPlane = FarPlane,
            };
        }

        /// <summary>
        /// 构造 Unity 使用的投影矩阵（OpenGL 约定，z 在 [-1,1]）。
        ///
        /// 由针孔模型推导，设近平面 n：
        ///   l = -cx·n/fx,  r = (W-cx)·n/fx
        ///   b = -(H-cy)·n/fy,  t = cy·n/fy      （这里的 cy 是 Unity 口径、自底边起算）
        /// 代入 OpenGL 投影矩阵的通用形式即得下面四项。
        /// </summary>
        public Matrix4x4 ToProjectionMatrix()
        {
            var n = NearPlane;
            var f = FarPlane;

            // cy 从 OpenCV 口径（自顶边）翻成 Unity 口径（自底边）
            var cyUnity = height - cy;

            var m = new Matrix4x4();
            m[0, 0] = (float)(2.0 * fx / width);
            m[0, 2] = (float)(1.0 - 2.0 * cx / width);
            m[1, 1] = (float)(2.0 * fy / height);
            m[1, 2] = (float)(2.0 * cyUnity / height - 1.0);
            m[2, 2] = -(f + n) / (f - n);
            m[2, 3] = -2f * n * f / (f - n);
            m[3, 2] = -1f;
            m[3, 3] = 0f;
            return m;
        }

        public override string ToString() =>
            $"{width}x{height} fx={fx:F3} fy={fy:F3} cx={cx:F3} cy={cy:F3} " +
            $"hFov={HorizontalFovDeg:F2}deg vFov={VerticalFovDeg:F2}deg";
    }
}
