// 自适应条带立体匹配的实现。论文公式编号在注释中标出。

#include "AdaptiveStripStereo.hpp"
#include "log.hpp"

#include <opencv2/imgproc.hpp>
#include <opencv2/calib3d.hpp>   // cv::StereoSGBM
#include <algorithm>
#include <atomic>
#include <cmath>
#include <fstream>
#include <thread>
#include <vector>

namespace {

// ---------------------------------------------------------------------------
// 与稠密路径一致的 SGBM 调用封装
//
// 必须严格复用 wass_stereo.cpp 里 sgbm_dense_stereo 的约定，否则条带版与基线不可比：
//   1) 左右图各做 numDisp 列的零填充（右图在列 numDisp，左图在列 numDisp + disp_offset）
//   2) 调用顺序是 compute(right_image, left_image)（WASS 的历史约定，交换参数）
//   3) 输出裁回 [numDisp, cols+numDisp) 区间
//   4) clean_and_convert：raw/16，只保留 (minDisp, minDisp+numDisp] 区间的值
// ---------------------------------------------------------------------------
cv::Mat sgbm_raw( const cv::Mat& left, const cv::Mat& right,
                  int min_disp, int num_disp, int winsize,
                  int p1_mult, int p2_mult, int uniqueness, int disp12maxdiff,
                  int prefilter_cap, int speckle_range, int speckle_window )
{
    if( num_disp < 16 ) num_disp = 16;
    num_disp = ((num_disp + 15) / 16) * 16;   // OpenCV 要求 16 的倍数

    const int P1 = p1_mult * winsize * winsize;
    const int P2 = p2_mult * winsize * winsize;

    cv::Ptr<cv::StereoSGBM> sgbm = cv::StereoSGBM::create( min_disp, num_disp, winsize, P1, P2 );
    sgbm->setUniquenessRatio( uniqueness );
    sgbm->setDisp12MaxDiff( disp12maxdiff );
    sgbm->setPreFilterCap( prefilter_cap );
    sgbm->setSpeckleRange( speckle_range );
    sgbm->setSpeckleWindowSize( speckle_window );

    // 零填充宽度必须 >= 最大搜索视差 (min_disp + num_disp)，否则参考图最左侧
    // 一段会去和零填充区匹配，产生大量错误视差。
    // 原版稠密路径的 min_disp 恒为 1，填充 numberOfDisparities 恰好够用；
    // 条带版的 min_disp 是该带的绝对视差下界，必须显式算进去。
    const int pad = min_disp + num_disp;
    const int img_w = left.cols + pad;
    cv::Mat left_padded = cv::Mat::zeros( left.rows, img_w, CV_8UC1 );
    left.copyTo( left_padded.colRange( pad, pad + left.cols ) );

    cv::Mat right_padded = cv::Mat::zeros( right.rows, img_w, CV_8UC1 );
    right.copyTo( right_padded.colRange( pad, pad + right.cols ) );

    cv::Mat raw;
    sgbm->compute( right_padded, left_padded, raw );   // 参数顺序与 WASS 一致
    raw = raw.colRange( pad, pad + right.cols );

    // clean_and_convert_disparity 的等价实现
    cv::Mat out = cv::Mat::zeros( raw.rows, raw.cols, CV_32FC1 );
    for( int i = 0; i < raw.rows; ++i )
    {
        const short* pRaw = raw.ptr<short>( i );
        float* pOut = out.ptr<float>( i );
        for( int j = 0; j < raw.cols; ++j )
        {
            float d = (float)pRaw[j] / 16.0f;
            if( d <= min_disp || d > min_disp + num_disp ) continue;
            pOut[j] = d;
        }
    }
    return out;
}

struct Strip
{
    int top = 0;        // 名义上边界（含）
    int bot = 0;        // 名义下边界（不含）
    double d_top = 0.0; // 该带顶部的预测视差
    double d_bot = 0.0;
};

inline int clampi( int v, int lo, int hi ) { return v < lo ? lo : (v > hi ? hi : v); }

// 先验缓存：论文 Algorithm 1 一次性初始化后供所有后续帧复用。
// WASS 每帧是一个独立进程，所以必须落盘。
struct CachedPrior
{
    bool ok = false;
    int y_start = 0, y_end = 0;
    double a = 0.0, b = 0.0;
};

CachedPrior load_prior( const std::string& path )
{
    CachedPrior c;
    if( path.empty() ) return c;
    std::ifstream f( path );
    if( !f ) return c;
    if( f >> c.y_start >> c.y_end >> c.a >> c.b ) c.ok = true;
    return c;
}

void save_prior( const std::string& path, int ys, int ye, double a, double b )
{
    if( path.empty() ) return;
    std::ofstream f( path );
    if( !f ) return;
    f << ys << " " << ye << " " << a << " " << b << "\n";
}

} // namespace


cv::Mat strip_wise_stereo( const cv::Mat& left, const cv::Mat& right, const StripParams& p )
{
    LOG_SCOPE( "strip_wise_stereo" );
    const int H = left.rows;
    const int W = left.cols;
    LOGI << "=== 自适应条带立体匹配 ===";
    LOGI << "  参数: N=" << p.N << " ks=" << p.ks << " s=" << p.s << " ov=" << p.ov
         << " tau=" << p.tau << " gamma=" << p.gamma
         << " rmin=" << p.rmin << " sigma_max=" << p.sigma_max
         << " 策略=" << p.strategy;

    // =======================================================================
    // Algorithm 1: 行视差先验初始化
    //   论文 2.3.1 节。用一次全范围 SGBM 得到 D0，逐行统计后拟合出行视差模型。
    // =======================================================================
    CachedPrior cached = load_prior( p.prior_cache_path );

    int    y_start = 0, y_end = H - 1;
    double a = 0.0, b = 0.0;

    if( cached.ok )
    {
        // 复用已有先验：完全跳过全范围 SGBM —— 这正是论文加速的来源
        y_start = cached.y_start; y_end = cached.y_end; a = cached.a; b = cached.b;
        LOGI << "Algorithm 1: 复用已缓存的先验（跳过全范围 SGBM）"
             << "  y=[" << y_start << "," << y_end << "]  d^(y)=" << a << "+" << b << "*y";
    }
    else
    {
    LOGI << "Algorithm 1: 全范围 SGBM 求初始视差 D0（仅首帧执行一次）";
    cv::Mat D0 = sgbm_raw( left, right, p.min_disp, p.max_disp, p.winsize,
                           p.p1_mult, p.p2_mult, p.uniqueness, p.disp12maxdiff,
                           p.prefilter_cap, p.speckle_range, p.speckle_window );

    std::vector<double> row_mean( H, 0.0 ), row_std( H, 0.0 ), row_ratio( H, 0.0 );
    std::vector<int>    row_valid( H, 0 );
    for( int y = 0; y < H; ++y )
    {
        const float* row = D0.ptr<float>( y );
        double sum = 0.0; int cnt = 0;
        for( int x = 0; x < W; ++x ) if( row[x] > 0 ) { sum += row[x]; ++cnt; }
        row_valid[y] = cnt;
        row_ratio[y] = (double)cnt / W;
        if( cnt == 0 ) continue;
        row_mean[y] = sum / cnt;
        double ss = 0.0;
        for( int x = 0; x < W; ++x ) if( row[x] > 0 ) { double d = row[x] - row_mean[y]; ss += d*d; }
        row_std[y] = ( cnt > 1 ) ? std::sqrt( ss / (cnt - 1) ) : 0.0;
    }

    // Vvalid = { y | r(y) >= rmin, sigma(y) <= sigma_max }，取最长连续区间
    LOGI << "  逐行统计抽样（行: 有效比例r / 标准差sigma / 均值mu）:";
    for( int y = 0; y < H; y += std::max( 1, H / 10 ) )
        LOGI << "    y=" << y << ": r=" << row_ratio[y]
             << " sigma=" << row_std[y] << " mu=" << row_mean[y];
    int y_start = 0, y_end = H - 1, best_len = 0, cur_start = -1;
    for( int y = 0; y < H; ++y )
    {
        // 离散度上限：sigma_max_rel > 0 时按该行自身的视差量级归一化，
        // 否则沿用论文的绝对像素阈值。用 μ(y) 而不是拟合值，是因为这一步
        // 发生在拟合之前（否则循环依赖）。
        double sigma_limit = ( p.sigma_max_rel > 0.0 && row_valid[y] > 0 )
                           ? p.sigma_max_rel * row_mean[y]
                           : p.sigma_max;
        bool ok = ( row_ratio[y] >= p.rmin ) && ( row_std[y] <= sigma_limit );
        if( ok )
        {
            if( cur_start < 0 ) cur_start = y;
            int len = y - cur_start + 1;
            if( len > best_len ) { best_len = len; y_start = cur_start; y_end = y; }
        }
        else cur_start = -1;
    }
    if( best_len == 0 )
    {
        LOGI << "  未找到有效行区间，回退到整幅图像";
        y_start = 0; y_end = H - 1;
    }
    LOGI << "  有效海面行区间 [" << y_start << ", " << y_end << "]  高度 " << (y_end - y_start + 1) << " px";

    // 工作模型 d^(y) = a + b*y，按有效像素数加权最小二乘（论文 Eq.6）
    double sw = 0, swx = 0, swy = 0, swxy = 0, swx2 = 0;
    for( int y = y_start; y <= y_end; ++y )
    {
        if( row_valid[y] == 0 ) continue;
        double w = row_valid[y], m = row_mean[y];
        sw += w; swx += w*y; swy += w*m; swxy += w*y*m; swx2 += w*y*y;
    }
    a = 0.0; b = 0.0;
    double denom = sw * swx2 - swx * swx;
    if( std::fabs( denom ) > 1e-10 )
    {
        b = ( sw * swxy - swx * swy ) / denom;
        a = ( swy - b * swx ) / sw;
    }
    else if( sw > 0 ) a = swy / sw;

    // 拟合质量（论文报告 R2fit > 0.998、残差 RMSE 0.59~1.99 px）
    {
        double ss_res = 0, ss_tot = 0, mean_m = swy / std::max( 1.0, sw ), n = 0;
        for( int y = y_start; y <= y_end; ++y )
        {
            if( row_valid[y] == 0 ) continue;
            double pred = a + b*y, d = row_mean[y] - pred;
            ss_res += row_valid[y] * d * d;
            ss_tot += row_valid[y] * ( row_mean[y] - mean_m ) * ( row_mean[y] - mean_m );
            n += row_valid[y];
        }
        double r2 = ss_tot > 0 ? 1.0 - ss_res / ss_tot : 0.0;
        LOGI << "  先验拟合: d^(y) = " << a << " + " << b << "*y   R2fit=" << r2
             << "  RMSE=" << std::sqrt( ss_res / std::max( 1.0, n ) ) << " px";
    }

    save_prior( p.prior_cache_path, y_start, y_end, a, b );
    } // end else（未命中缓存）
    const double d_top = a + b * y_start;
    const double d_bot = a + b * y_end;

    // =======================================================================
    // 自适应分带（论文 2.3.2 节）
    // =======================================================================
    const int N = std::max( 1, p.N );
    std::vector<Strip> strips( N );
    const std::string strat = p.strategy;

    auto disp_at = [&]( int y ) { return a + b * y; };

    if( strat == "uniform" )
    {
        for( int i = 0; i < N; ++i )
        {
            strips[i].top = y_start + (int)std::lround( (double)( y_end - y_start + 1 ) * i / N );
            strips[i].bot = y_start + (int)std::lround( (double)( y_end - y_start + 1 ) * ( i + 1 ) / N );
        }
    }
    else if( strat == "equal-cost" || strat == "hybrid" )
    {
        // 等代价：条带代价 C_i ~ h_i * W * |D_i|（论文 Eq.11）。
        // 用行视差的斜率把"等代价"转为逐个条带的视差跨度上界，
        // 再按累计代价均分；hybrid 在代价均分后再用视差跨度做一次收缩平衡。
        double total = 0.0;
        std::vector<double> cum( H + 1, 0.0 );
        for( int y = y_start; y <= y_end; ++y )
        {
            double slope = std::fabs( b );                 // |dd/dy|
            double w = std::max( 1.0, slope * p.ks );      // 该行的单位代价（视差跨度近似）
            total += w;
            cum[y + 1] = total;
        }
        int prev = y_start;
        for( int i = 0; i < N; ++i )
        {
            double target = total * ( i + 1 ) / N;
            int y = prev;
            while( y < y_end && cum[y + 1] < target ) ++y;
            strips[i].top = prev;
            strips[i].bot = ( i == N - 1 ) ? ( y_end + 1 ) : ( y + 1 );
            prev = strips[i].bot;
        }
        if( strat == "hybrid" )
        {
            // 混合：把等代价划出的边界向"等视差"方向拉一半，缓解近场条带过窄。
            std::vector<Strip> hybrid( N );
            for( int i = 0; i < N; ++i )
            {
                int uni = y_start + (int)std::lround( (double)( y_end - y_start + 1 ) * i / N );
                hybrid[i].top = ( strips[i].top + uni ) / 2;
            }
            for( int i = 0; i < N; ++i )
                hybrid[i].bot = ( i == N - 1 ) ? ( y_end + 1 ) : hybrid[i + 1].top;
            strips.swap( hybrid );
        }
    }
    else   // equal-disparity（默认）与未知策略
    {
        if( strat != "equal-disparity" )
            LOGI << "  未知策略 '" << strat << "'，回退到 equal-disparity";
        // 把 [d_top, d_bot] 等分，再用工作模型的反函数求对应的行号（论文 Eq.10）
        for( int i = 0; i < N; ++i )
        {
            double frac0 = (double)i / N, frac1 = (double)( i + 1 ) / N;
            double d0 = d_top + ( d_bot - d_top ) * frac0;
            double d1 = d_top + ( d_bot - d_top ) * frac1;
            double y0 = std::fabs( b ) > 1e-9 ? ( d0 - a ) / b : y_start;
            double y1 = std::fabs( b ) > 1e-9 ? ( d1 - a ) / b : y_end + 1;
            strips[i].top = ( i == 0 ) ? y_start : strips[i - 1].bot;
            strips[i].bot = clampi( (int)std::lround( y1 ), strips[i].top + 1, y_end + 1 );
        }
        strips[N - 1].bot = y_end + 1;
    }

    // 修正单调性与合法性
    for( int i = 0; i < N; ++i )
    {
        strips[i].top = clampi( strips[i].top, y_start, y_end );
        strips[i].bot = clampi( strips[i].bot, strips[i].top + 1, y_end + 1 );
        strips[i].d_top = disp_at( strips[i].top );
        strips[i].d_bot = disp_at( strips[i].bot );
        LOGI << "  Strip " << i << ": rows [" << strips[i].top << ", " << strips[i].bot
             << ")  预测视差 [" << strips[i].d_top << ", " << strips[i].d_bot << "]";
    }

    // =======================================================================
    // Algorithm 2: 稀疏坐标映射 + 条带级 SGBM
    //   论文 2.3.3 节。每个条带降采样 s 倍后做局部范围匹配，
    //   再把结果按 (u,v,d) = (s*us, s*vs, s*ds) 还原。
    // =======================================================================
    LOGI << "Algorithm 2: 条带级稀疏匹配";
    cv::Mat fused = cv::Mat::zeros( H, W, CV_32FC1 );
    std::vector<cv::Mat> strip_disp( N );
    std::vector<int> strip_etop( N ), strip_ebot( N );

    for( int i = 0; i < N; ++i )
    {
        // 重叠：向两侧各扩 ov/2，供后续边界融合（论文 Fig.4 的 ov）
        strip_etop[i] = clampi( strips[i].top - p.ov / 2, 0, H - 1 );
        strip_ebot[i] = clampi( strips[i].bot + p.ov / 2, strip_etop[i] + 1, H );
    }

    // 单条带的完整匹配流程。只写 strip_disp[i]、不触碰其它条带的数据，可安全并发。
    auto match_strip = [&]( int i )
    {
        const Strip& st = strips[i];
        const int etop = strip_etop[i], ebot = strip_ebot[i];
        cv::Mat sl = left.rowRange( etop, ebot ), sr = right.rowRange( etop, ebot );

        // 局部视差搜索区间（论文 Eq.7，注意不对称：下界除 ks、上界乘 ks）
        double dlo = st.d_top / p.ks, dhi = st.d_bot * p.ks;
        if( dlo > dhi ) std::swap( dlo, dhi );
        int dmin = clampi( (int)std::floor( dlo ) - 1, 0, p.max_disp - 16 );
        int dspan = (int)std::ceil( dhi + 1 ) - dmin + 16;
        dspan = clampi( ((dspan + 15) / 16) * 16, 16, p.max_disp );

        cv::Mat sdisp;
        if( p.s > 1 )
        {
            cv::Mat sl_ds, sr_ds;
            cv::resize( sl, sl_ds, cv::Size(), 1.0 / p.s, 1.0 / p.s, cv::INTER_AREA );
            cv::resize( sr, sr_ds, cv::Size(), 1.0 / p.s, 1.0 / p.s, cv::INTER_AREA );
            cv::Mat d_ds = sgbm_raw( sl_ds, sr_ds, dmin / p.s, dspan / p.s, p.winsize,
                                     p.p1_mult, p.p2_mult, p.uniqueness, p.disp12maxdiff,
                                     p.prefilter_cap, p.speckle_range, p.speckle_window );
            // 还原到原分辨率。
            //
            // 论文 Algorithm 2 的还原式是 (u,v,d) = (s*us, s*vs, s*ds)，得到的是**稀疏**样本。
            // 但 WASS 的后处理（finalize_disparity）假设视差图是稠密的：它先按最近邻/双三次
            // 缩放到 ROI，再做形态学腐蚀剔除孤立点。稀疏图（每隔 s 像素一个点）会被腐蚀
            // 几乎全部抹掉——实测 s=2 时连通域从 201 万骤降到 5 万，而 s=1 正常。
            //
            // 因此这里把每个采样值铺满它代表的 s*s 块，保持"以 1/s 分辨率匹配"的计算收益，
            // 同时产出与后处理兼容的稠密图。
            sdisp = cv::Mat::zeros( sl.rows, sl.cols, CV_32FC1 );
            for( int r = 0; r < d_ds.rows; ++r )
            {
                const float* pr = d_ds.ptr<float>( r );
                for( int c = 0; c < d_ds.cols; ++c )
                {
                    if( pr[c] <= 0 ) continue;
                    float v = pr[c] * p.s;
                    int rr0 = r * p.s, cc0 = c * p.s;
                    for( int dr = 0; dr < p.s; ++dr )
                    {
                        int rr = rr0 + dr;
                        if( rr >= sdisp.rows ) break;
                        float* pd = sdisp.ptr<float>( rr );
                        for( int dc = 0; dc < p.s; ++dc )
                        {
                            int cc = cc0 + dc;
                            if( cc < sdisp.cols ) pd[cc] = v;
                        }
                    }
                }
            }
        }
        else
        {
            sdisp = sgbm_raw( sl, sr, dmin, dspan, p.winsize, p.p1_mult, p.p2_mult,
                              p.uniqueness, p.disp12maxdiff, p.prefilter_cap,
                              p.speckle_range, p.speckle_window );
        }
        strip_disp[i] = sdisp;
    };

    // 论文 3.2.1 节："the strip-wise stereo matching was parallelized across strips.
    // The horizontal strips were assigned to multiple CPU workers, and the local SGBM
    // matching tasks for different strips were executed concurrently."
    //
    // 用 std::thread 显式并行而不是 cv::parallel_for_，因为需要同时把 OpenCV 内部
    // 线程数压到 1：否则 N 条带并发 × 每条带内部 OpenCV 自己的并行会严重超订
    // （本机 28 核，6 条带各开满就是 168 线程）。
    {
        const int prev_threads = cv::getNumThreads();
        cv::setNumThreads( 1 );

        const int nworkers = std::min( N, std::max( 1, (int)std::thread::hardware_concurrency() ) );
        if( nworkers <= 1 )
        {
            for( int i = 0; i < N; ++i ) match_strip( i );
        }
        else
        {
            std::atomic<int> next( 0 );
            std::vector<std::thread> pool;
            pool.reserve( nworkers );
            for( int w = 0; w < nworkers; ++w )
            {
                pool.emplace_back( [&]() {
                    for( ;; )
                    {
                        int i = next.fetch_add( 1 );
                        if( i >= N ) break;
                        match_strip( i );
                    }
                } );
            }
            for( auto& t : pool ) t.join();
        }
        LOGI << "  条带并行: " << nworkers << " 个 worker（OpenCV 内部线程数压到 1）";
        cv::setNumThreads( prev_threads );
    }

    // 串行写入融合图。相邻条带的扩展行范围互相重叠，并行写会竞争；
    // 这一步只是内存拷贝，开销可忽略。
    for( int i = 0; i < N; ++i )
    {
        const cv::Mat& sdisp = strip_disp[i];
        const int etop = strip_etop[i];
        for( int r = 0; r < sdisp.rows; ++r )
        {
            const float* pr = sdisp.ptr<float>( r );
            float* pd = fused.ptr<float>( etop + r );
            for( int c = 0; c < W; ++c ) if( pr[c] > 0 ) pd[c] = pr[c];
        }
    }

    // -----------------------------------------------------------------------
    // 条带边界融合（论文 Eq.12/13/14）
    //   Eq.12 Hermite 权重: wl(t)=3t^2-2t^3, wu=1-wl
    //   Eq.13 条件: |du-dl| < tau 且 |dy du| < gamma 且 |dy dl| < gamma
    //   Eq.14 决策: 满足条件则加权融合，否则取梯度更小的一条
    // -----------------------------------------------------------------------
    auto grad_y = [&]( const cv::Mat& d, int r, int c ) -> float {
        int r0 = r - p.s, r1 = r + p.s;
        auto at = [&]( int rr ) -> float {
            if( rr < 0 || rr >= d.rows ) return 0.0f;
            // 稀疏图上取该行最近的已填值
            for( int k = 0; k < p.s; ++k )
            {
                int cc = c - ( c % p.s ) + k;
                if( cc < d.cols && d.at<float>( rr, cc ) > 0 ) return d.at<float>( rr, cc );
            }
            return 0.0f;
        };
        float v0 = at( r0 ), v1 = at( r1 );
        float span = ( r1 - r0 );
        if( span <= 0 || v0 <= 0 || v1 <= 0 ) return 0.0f;
        return ( v1 - v0 ) / span;
    };

    for( int i = 0; i + 1 < N; ++i )
    {
        const Strip& upper = strips[i];
        const Strip& lower = strips[i + 1];
        // 重叠区 = 上下两条带扩展后行范围的交集
        int etop_u = clampi( upper.top - p.ov / 2, 0, H - 1 );
        int ebot_l = clampi( lower.bot + p.ov / 2, 0, H );
        int ostart = std::max( upper.top, lower.top );
        int oend = std::min( upper.bot, lower.bot );
        if( oend <= ostart ) continue;

        for( int r = ostart; r < oend; ++r )
        {
            double t = (double)( r - ostart ) / ( oend - ostart );
            double wl = 3.0 * t * t - 2.0 * t * t * t;   // Eq.12
            double wu = 1.0 - wl;
            int ru = r - etop_u;
            int rl = r - ( lower.top - p.ov / 2 );
            for( int c = 0; c < W; ++c )
            {
                float du = 0, dl = 0;
                if( ru >= 0 && ru < strip_disp[i].rows )    du = strip_disp[i].at<float>( ru, c );
                if( rl >= 0 && rl < strip_disp[i + 1].rows ) dl = strip_disp[i + 1].at<float>( rl, c );
                if( du <= 0 && dl <= 0 ) continue;
                if( du <= 0 ) { fused.at<float>( r, c ) = dl; continue; }
                if( dl <= 0 ) { fused.at<float>( r, c ) = du; continue; }

                float gu = grad_y( strip_disp[i], ru, c );
                float gl = grad_y( strip_disp[i + 1], rl, c );
                bool cond = ( std::fabs( du - dl ) < p.tau )
                         && ( std::fabs( gu ) < p.gamma ) && ( std::fabs( gl ) < p.gamma );
                float out;
                if( cond ) out = (float)( wu * du + wl * dl );       // Eq.14 第一支
                else if( std::fabs( gu ) <= std::fabs( gl ) ) out = du;  // 第二支
                else out = dl;                                           // 第三支
                fused.at<float>( r, c ) = out;
            }
        }
    }

    LOGI << "条带匹配与融合完成";
    return fused;
}
