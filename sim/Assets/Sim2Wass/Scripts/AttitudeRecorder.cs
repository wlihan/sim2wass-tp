// 船体姿态与机体系 IMU 记录
//
// 论文 B 记录的是"每帧图像 + 同步的船舶姿态欧拉角三元组"。这里做得更稳一点：
//   原始数据  = 世界坐标下的位置与四元数（无歧义，永远可重算）
//   派生数据  = 偏航/纵摇/横摇三元组（便于直接使用）
// 这样即便以后发现欧拉角约定需要调整，也不必重跑仿真。
//
// IMU 由船体 Rigidbody 在每个物理步导出：
//   加速度 = 机体系比力（静止时包含向上约 9.81 m/s² 的反作用力）
//   角速度 = 机体系刚体角速度
// 逐帧姿态仍同步写入 poses.json；高频原始样本单独写入 metadata/imu.json。
//
// 角度约定（Unity 口径，已在字段注释中写明）：
//   yawDeg   绕世界 Y 轴，0 = 世界 +Z 方向，俯视时顺时针为正
//   pitchDeg 绕（偏航后的）X 轴，正值 = 船头朝下
//   rollDeg  绕（偏航+纵摇后的）Z 轴，正值 = 船体顶部向左倾

using System;
using System.Collections.Generic;
using System.IO;
using System.Text;
using UnityEngine;

namespace Sim2Wass
{
    [DisallowMultipleComponent]
    public class AttitudeRecorder : MonoBehaviour
    {
        [Tooltip("被记录的船体。留空则记录自身。")]
        public Transform Subject;

        [Tooltip("船体刚体。留空则自动从 Subject 获取，用于原生 IMU 加速度/角速度")]
        public Rigidbody Body;

        [Tooltip("是否每帧自动记录")]
        public bool LogEveryFrame = true;

        [Tooltip("是否在 FixedUpdate 记录高频机体系 IMU")]
        public bool LogImu = true;

        [Tooltip("预分配容量，避免运行时扩容")]
        public int Capacity = 200000;

        [Serializable]
        public class AttitudeSample
        {
            public int frame;
            public float t;          // 仿真时间（秒）
            public float px, py, pz; // 世界坐标位置（米）
            public float qx, qy, qz, qw;
            public float yawDeg, pitchDeg, rollDeg;
            public float fx, fy, fz; // 船头方向（世界）
            public float ux, uy, uz; // 船体上方向（世界）
            // 机体系传感器量：比力（m/s²）和角速度（rad/s）
            public float ax, ay, az, gx, gy, gz;
        }

        [Serializable]
        public class ImuSample
        {
            public float t;
            public float ax, ay, az;
            public float gx, gy, gz;
            // 首个物理步还没有速度差分，此时角速度有效、加速度无效。
            public bool acceleration_valid;
        }

        [Serializable]
        class SampleList
        {
            public string subject;
            public int count;
            public List<AttitudeSample> samples = new List<AttitudeSample>();
        }

        [Serializable]
        class ImuSampleList
        {
            public string frame;
            public float sample_rate_hz;
            public int count;
            public List<ImuSample> samples = new List<ImuSample>();
        }

        readonly List<AttitudeSample> _samples = new List<AttitudeSample>();
        readonly List<ImuSample> _imuSamples = new List<ImuSample>();
        bool _hasLastVelocity;
        float _lastSampleTime;
        Vector3 _lastVelocity;
        bool _hasLastImuVelocity;
        float _lastImuTime;
        Vector3 _lastImuVelocity;

        public IReadOnlyList<AttitudeSample> Samples => _samples;
        public IReadOnlyList<ImuSample> ImuSamples => _imuSamples;
        public int Count => _samples.Count;
        public float ImuSampleRateHz => 1f / Mathf.Max(Time.fixedDeltaTime, 1e-6f);

        Transform Target => Subject != null ? Subject : transform;

        void Awake()
        {
            if (Capacity > 0) _samples.Capacity = Capacity;
            if (Body == null) Body = Target.GetComponent<Rigidbody>();
        }

        void LateUpdate()
        {
            if (LogEveryFrame) Record();
        }

        void FixedUpdate()
        {
            if (LogImu) RecordImu();
        }

        public void Clear()
        {
            _samples.Clear();
            _imuSamples.Clear();
            _hasLastVelocity = false;
            _hasLastImuVelocity = false;
        }

        public AttitudeSample Record()
        {
            var tr = Target;
            var q = tr.rotation;
            var s = new AttitudeSample
            {
                frame = Time.frameCount,
                t = Time.time,
                px = tr.position.x,
                py = tr.position.y,
                pz = tr.position.z,
                qx = q.x,
                qy = q.y,
                qz = q.z,
                qw = q.w,
            };

            Decompose(q, out var yaw, out var pitch, out var roll);
            s.yawDeg = yaw;
            s.pitchDeg = pitch;
            s.rollDeg = roll;

            var f = tr.forward;
            var u = tr.up;
            s.fx = f.x; s.fy = f.y; s.fz = f.z;
            s.ux = u.x; s.uy = u.y; s.uz = u.z;

            if (Body != null)
            {
                var dt = Time.time - _lastSampleTime;
                if (_hasLastVelocity && dt > 1e-6f)
                {
                    // Unity accelerometer convention: proper acceleration,
                    // including the upward reaction to gravity when static.
                    var worldAccel = (Body.velocity - _lastVelocity) / dt;
                    var specificForceWorld = worldAccel - Physics.gravity;
                    var specificForceBody = tr.InverseTransformDirection(
                        specificForceWorld);
                    var angularVelocityBody = tr.InverseTransformDirection(
                        Body.angularVelocity);
                    s.ax = specificForceBody.x;
                    s.ay = specificForceBody.y;
                    s.az = specificForceBody.z;
                    s.gx = angularVelocityBody.x;
                    s.gy = angularVelocityBody.y;
                    s.gz = angularVelocityBody.z;
                }
                _lastVelocity = Body.velocity;
                _lastSampleTime = Time.time;
                _hasLastVelocity = true;
            }

            _samples.Add(s);
            return s;
        }

        void RecordImu()
        {
            if (Body == null) return;
            var tr = Target;
            var now = Time.fixedTime;
            var s = new ImuSample { t = now };
            var angularVelocityBody = tr.InverseTransformDirection(
                Body.angularVelocity);
            s.gx = angularVelocityBody.x;
            s.gy = angularVelocityBody.y;
            s.gz = angularVelocityBody.z;
            var dt = now - _lastImuTime;
            if (_hasLastImuVelocity && dt > 1e-6f)
            {
                var worldAccel = (Body.velocity - _lastImuVelocity) / dt;
                var specificForceWorld = worldAccel - Physics.gravity;
                var specificForceBody = tr.InverseTransformDirection(
                    specificForceWorld);
                s.ax = specificForceBody.x;
                s.ay = specificForceBody.y;
                s.az = specificForceBody.z;
                s.acceleration_valid = true;
            }
            _lastImuVelocity = Body.velocity;
            _lastImuTime = now;
            _hasLastImuVelocity = true;
            _imuSamples.Add(s);
        }

        /// <summary>
        /// 把世界姿态分解成 偏航 / 纵摇 / 横摇。
        /// 做法：先取出纯偏航分量，再对准到水平系，剩下的就只含纵摇与横摇了。
        /// </summary>
        public static void Decompose(Quaternion worldRotation, out float yawDeg, out float pitchDeg, out float rollDeg)
        {
            var forward = worldRotation * Vector3.forward;

            // 偏航：船头方向在水平面上的投影
            yawDeg = Mathf.Atan2(forward.x, forward.z) * Mathf.Rad2Deg;

            // 去掉偏航后，剩余姿态只含纵摇与横摇
            var yawOnly = Quaternion.Euler(0f, yawDeg, 0f);
            var residual = Quaternion.Inverse(yawOnly) * worldRotation;
            var e = residual.eulerAngles;

            pitchDeg = Mathf.DeltaAngle(0f, e.x);
            rollDeg = Mathf.DeltaAngle(0f, e.z);
        }

        /// <summary>把记录的姿态序列写成 JSON。</summary>
        public bool WriteJson(string path)
        {
            var payload = new SampleList
            {
                subject = Target.name,
                count = _samples.Count,
                samples = new List<AttitudeSample>(_samples),
            };

            var dir = Path.GetDirectoryName(path);
            if (!string.IsNullOrEmpty(dir)) Directory.CreateDirectory(dir);

            File.WriteAllText(
                path,
                JsonUtility.ToJson(payload, true),
                new UTF8Encoding(false));
            return true;
        }

        public bool WriteImuJson(string path)
        {
            var payload = new ImuSampleList
            {
                frame = Target.name,
                sample_rate_hz = ImuSampleRateHz,
                count = _imuSamples.Count,
                samples = new List<ImuSample>(_imuSamples),
            };
            var dir = Path.GetDirectoryName(path);
            if (!string.IsNullOrEmpty(dir)) Directory.CreateDirectory(dir);
            File.WriteAllText(
                path,
                JsonUtility.ToJson(payload, true),
                new UTF8Encoding(false));
            return true;
        }
    }
}
