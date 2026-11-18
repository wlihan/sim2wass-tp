// 自适应条带立体匹配（论文复现）
//
//   Hongfei Yao et al., "An efficient three-dimensional ocean wave reconstruction
//   method based on adaptive strip-wise stereo matching", Ocean Engineering 365 (2026) 127350.
//
// 论文的核心主张：固定平台上俯视观测时，图像行与观测距离单调对应，
// 因而视差随行号近似仿射变化。据此把全图统一的大范围视差搜索，
// 换成"每行只在自己预测值附近搜索一个窄窗口"，再配合稀疏坐标映射降采样，
// 在保持重建质量的前提下大幅降低匹配耗时。
//
// 本文件与 wass_stereo.cpp 的关系：
//   sgbm_dense_stereo()  -> 原版全范围 SGBM（基线）
//   strip_wise_stereo()  -> 本文件（论文方法），二者输出同为 disp_float，
//   共用 finalize_disparity() 的后处理，只有匹配阶段不同。

#ifndef ADAPTIVE_STRIP_STEREO_HPP
#define ADAPTIVE_STRIP_STEREO_HPP

#include <opencv2/core.hpp>
#include <string>

/// 全部参数由调用方（wass_stereo.cpp）从 INCFG 读出后传入。
/// 这样做是为了避开 INCFG_GET 的跨翻译单元 dynamic_cast 问题：
/// INCFG_GET(NAME) 展开成 incfg_NAME_Option()，依赖同 TU 内的类定义。
struct StripParams
{
    // --- 论文 Table 3 默认值 ---
    int    N            = 6;           // 条带数
    double ks           = 1.5;         // 安全裕度系数
    int    s            = 2;           // 降采样因子
    int    ov           = 32;          // 重叠宽度（像素）
    int    tau          = 3;           // 一致性阈值（像素）
    double gamma        = 5.0;         // 梯度稳定性阈值（像素）
    double rmin         = 0.5;         // 有效匹配率阈值（论文 0.5）
    double sigma_max    = 25.0;        // 视差离散度阈值（论文 25）
    /// 视差离散度阈值相对该行视差量级的比例（0 = 关闭，用上面的绝对值）。
    ///
    /// 论文的 sigma_max = 25 px 是按他们那套塔架数据的视差量级标定的绝对像素值，
    /// 直接搬到别的部署配置会失效：本工程的视差范围是 126~602 px（大 3~5 倍），
    /// 用 25 会把近场整段排除（实测有效行区间只剩顶部 237 行）。
    ///
    /// 行内视差离散度大致与视差本身成比例——同一个表面坡度产生的相对变化
    /// Δd/d = -ΔZ/Z 是常量，所以用相对阈值才具备跨配置的可移植性。
    double sigma_max_rel = 0.0;
    std::string strategy = "equal-disparity";  // uniform | equal-disparity | equal-cost | hybrid

    // --- 复用稠密路径的 SGBM 参数 ---
    int min_disp = 1;
    int max_disp = 640;
    int winsize  = 13;
    int p1_mult = 2, p2_mult = 64;
    int uniqueness = 1, disp12maxdiff = -1, prefilter_cap = 60;
    int speckle_range = 16, speckle_window = -70;

    /// 先验缓存路径。论文的 Algorithm 1 是**一次性初始化、之后所有帧复用**，
    /// 而 WASS 每帧起一个独立进程，所以先验必须落盘才能跨帧复用。
    /// 留空则每帧都重算（只用于调试，会失去加速效果）。
    std::string prior_cache_path;
};

/// 论文 Algorithm 1 + 2 的合并入口。
/// left/right 是校正并裁剪后的灰度图（对应 env.left_crop / env.right_crop）。
/// 返回与其同尺寸的浮点视差图，未做后处理，语义与 sgbm_dense_stereo 的 disp_float 一致。
cv::Mat strip_wise_stereo( const cv::Mat& left, const cv::Mat& right, const StripParams& p );

#endif
