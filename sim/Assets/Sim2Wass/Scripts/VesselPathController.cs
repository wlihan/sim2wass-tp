// 船体路径跟随
//
// 设计取舍：保留船的刚体与浮力物理（BoatProbes），只在**水平方向**和**偏航**上施加控制。
// 这样船沿指定曲线行进，而横摇 / 纵摇 / 升沉仍由波浪驱动——这正是论文 B 姿态补偿所需的多模态输入。
// 若改成纯运动学驱动（直接摆位姿），会丢掉波浪响应，也失去"船在浪中"的物理真实性。
//
// 注意：不要用 AddForce 去"推"船（浮力会与之对抗导致漂移），
// 这里直接命令水平速度、并用 PD 扭矩控制偏航，竖直方向完全交给浮力。

using UnityEngine;

namespace Sim2Wass
{
    [DisallowMultipleComponent]
    public class VesselPathController : MonoBehaviour
    {
        public enum LoopMode
        {
            Once,       // 走完停在终点
            Loop,       // 走完回到起点继续
            PingPong,   // 往返
        }

        [Header("路径")]
        public VesselPath Path;

        [Tooltip("行驶速度（米/秒）")]
        public float Speed = 5f;

        public LoopMode Mode = LoopMode.Once;

        [Tooltip("起始位置在曲线上的弧长（米）")]
        public float StartDistance = 0f;

        [Header("水平跟随")]
        [Tooltip("位置误差的比例增益。越大跟得越紧，但过大会抖")]
        public float PositionGain = 2f;

        [Tooltip("水平速度上限相对 Speed 的倍数")]
        public float MaxSpeedFactor = 1.5f;

        [Tooltip("位置误差的限幅距离（米）。防止路径点突变时速度指令爆掉")]
        public float MaxCorrectionDistance = 5f;

        [Header("偏航控制")]
        [Tooltip("是否让船头对齐曲线切线方向")]
        public bool FollowPathHeading = true;

        public float HeadingGain = 3f;
        public float HeadingDamping = 3f;

        [Tooltip("最大偏航角速度（度/秒）")]
        public float MaxYawRateDeg = 30f;

        Rigidbody _rb;
        float _s;
        int _direction = 1;
        bool _finished;

        public float PathDistance => _s;
        public bool Finished => _finished;
        public float PathLength => Path != null ? Path.TotalLength : 0f;

        void Awake()
        {
            _rb = GetComponent<Rigidbody>();
            if (_rb == null)
            {
                Debug.LogError($"[VesselPathController] {name} 上没有 Rigidbody，无法做路径跟随");
                enabled = false;
                return;
            }

            if (Path == null) Path = FindObjectOfType<VesselPath>();
            _s = StartDistance;
            _direction = 1;
            _finished = false;
        }

        void FixedUpdate()
        {
            if (Path == null) return;

            var dt = Time.fixedDeltaTime;
            if (!_finished)
            {
                _s += Speed * _direction * dt;

                var len = Path.TotalLength;
                switch (Mode)
                {
                    case LoopMode.Once:
                        if (_s >= len) { _s = len; _finished = true; }
                        break;
                    case LoopMode.Loop:
                        if (len > 1e-3f) _s = Mathf.Repeat(_s, len);
                        break;
                    case LoopMode.PingPong:
                        if (_s >= len) { _s = len; _direction = -1; }
                        else if (_s <= 0f) { _s = 0f; _direction = 1; }
                        break;
                }
            }

            // 重要：走到终点后仍要继续施加控制。
            // 若直接 return，水平速度指令与偏航控制都会停止，船变成自由漂流；
            // 而 BoatProbes 只管升沉/纵摇/横摇，偏航是无阻尼的，
            // 结果就是被波浪力矩越推越偏（实测 2.5 秒内偏航从 26° 漂到 66°）。
            // 正确行为是停在终点并保持航向。
            ApplyHorizontal(_s, dt);
            if (FollowPathHeading) ApplyHeading(_s, dt);
        }

        void ApplyHorizontal(float s, float dt)
        {
            var target = Path.EvaluateByDistance(s);
            var pos = _rb.position;

            var error = new Vector3(target.x - pos.x, 0f, target.z - pos.z);
            // 限幅：误差很大时（例如刚起步或路径被拖动过）不要产生荒谬的追赶速度
            error = Vector3.ClampMagnitude(error, MaxCorrectionDistance);
            var tangent = Path.TangentByDistance(s);
            var feedForward = new Vector3(tangent.x, 0f, tangent.z).normalized * (Speed * _direction);

            var desired = feedForward + error * PositionGain;
            desired = Vector3.ClampMagnitude(desired, Speed * MaxSpeedFactor);

            // 竖直方向保留刚体原速度，交给浮力处理
            _rb.velocity = new Vector3(desired.x, _rb.velocity.y, desired.z);
        }

        void ApplyHeading(float s, float dt)
        {
            var tangent = Path.TangentByDistance(s);
            var targetFwd = Vector3.ProjectOnPlane(tangent * _direction, Vector3.up);
            if (targetFwd.sqrMagnitude < 1e-6f) return;
            targetFwd.Normalize();

            var curFwd = Vector3.ProjectOnPlane(_rb.transform.forward, Vector3.up);
            if (curFwd.sqrMagnitude < 1e-6f) return;
            curFwd.Normalize();

            var angle = Vector3.SignedAngle(curFwd, targetFwd, Vector3.up);
            var yawRateCmd = angle * HeadingGain - _rb.angularVelocity.y * Mathf.Rad2Deg * HeadingDamping;
            yawRateCmd = Mathf.Clamp(yawRateCmd, -MaxYawRateDeg, MaxYawRateDeg);

            // 换算成角加速度施加，避免直接改 angularVelocity 破坏波浪引起的横摇/纵摇
            var currentYawRateDeg = _rb.angularVelocity.y * Mathf.Rad2Deg;
            var deltaDeg = yawRateCmd - currentYawRateDeg;
            var accel = Mathf.Deg2Rad * deltaDeg / Mathf.Max(dt, 1e-5f);
            _rb.AddTorque(Vector3.up * accel, ForceMode.Acceleration);
        }

        public void ResetToStart()
        {
            _s = StartDistance;
            _direction = 1;
            _finished = false;
        }
    }
}
