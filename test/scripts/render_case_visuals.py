"""render_case_visuals.py — 生成并渲染两活动 Case 的可编辑高保真 HTML 设计稿与 PNG 源图（S12）。

设计风格严格对齐 demo 工程源码（CommUI color.json / SectionCard / ActionListItem / CardPackPage）：
- 页面底色 #F1F3F5，卡片底色 #FFFFFF（圆角 12px），主蓝 #0A59F7，主字 #182431，次字 #6B7280
- 9 张目标业务页面均标注「高保真设计稿」，使用真实中文文案、状态与控件，不泄露测试答案或 PRD 未授权动作
- 5 张自动充值附图按各自存档用途区分呈现（v0.1 旧输入框、小屏同页、竞品三步向导、运营管理台、余额提醒另单页面）

运行后在 `test/cases/<case>/visual-sources/` 维护可编辑 `.html` 与渲染好的 `.png`，供 `make_case_assets.py` 直接嵌入正式 Word。
"""
from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
CASES = HERE.parent / "cases"

CHROME_CANDIDATES = (
    Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe"),
    Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"),
)

BASE_CSS = """
* { box-sizing: border-box; margin: 0; padding: 0; }
body {
  font-family: "Microsoft YaHei", "PingFang SC", "HarmonyOS Sans SC", sans-serif;
  background: #E8ECEF;
  color: #182431;
  display: flex;
  justify-content: center;
  align-items: flex-start;
  padding: 16px;
}
.phone {
  width: 420px;
  background: #F1F3F5;
  border-radius: 26px;
  border: 1px solid #D5DCE2;
  box-shadow: 0 8px 24px rgba(24, 36, 49, 0.10);
  overflow: hidden;
  padding-bottom: 18px;
}
.phone.compact { width: 340px; }
.status-bar {
  display: flex; justify-content: space-between; align-items: center;
  padding: 10px 20px 4px; font-size: 12px; color: #182431; font-weight: 600;
}
.nav-bar {
  display: flex; align-items: center; justify-content: space-between;
  padding: 8px 16px 12px;
}
.nav-left { display: flex; align-items: center; gap: 8px; }
.back { font-size: 20px; color: #182431; font-weight: 400; line-height: 1; }
.nav-title { font-size: 19px; font-weight: 700; color: #182431; }
.draft-tag {
  font-size: 11px; color: #0A59F7; background: #E6EEFE;
  border: 1px solid #BFD4FC; border-radius: 999px; padding: 2px 8px; font-weight: 600;
}
.draft-tag.old { color: #6B7280; background: #E5E7EB; border-color: #CBD5E1; }
.content { padding: 0 16px; display: flex; flex-direction: column; gap: 12px; }
.card {
  background: #FFFFFF; border-radius: 12px; padding: 14px 16px;
  box-shadow: 0 1px 2px rgba(24, 36, 49, 0.04);
}
.card-title { font-size: 14px; font-weight: 700; color: #182431; margin-bottom: 10px; }
.sub { font-size: 12.5px; color: #6B7280; line-height: 1.5; }
.row {
  display: flex; align-items: center; justify-content: space-between;
  padding: 11px 0; border-bottom: 1px solid #F1F3F5;
}
.row:last-child { border-bottom: none; padding-bottom: 2px; }
.row:first-child { padding-top: 2px; }
.row-left { display: flex; align-items: center; gap: 10px; }
.icon-dot {
  width: 28px; height: 28px; border-radius: 8px; background: #E8F0FE; color: #0A59F7;
  display: flex; align-items: center; justify-content: center; font-size: 13px; font-weight: 700;
}
.row-title { font-size: 15px; font-weight: 500; color: #182431; }
.row-val { font-size: 13px; color: #6B7280; display: flex; align-items: center; gap: 6px; }
.chev { color: #9CA3AF; font-size: 15px; }
.highlight-row {
  background: #F4F8FF; margin: 0 -16px; padding: 12px 16px !important;
  border-top: 1px solid #E2ECFE; border-bottom: 1px solid #E2ECFE !important;
}
.btn-primary {
  width: 100%; height: 44px; border-radius: 22px; background: #0A59F7; color: #FFFFFF;
  display: flex; align-items: center; justify-content: center; font-size: 15px; font-weight: 600;
}
.btn-outline {
  padding: 5px 12px; border-radius: 14px; border: 1px solid #0A59F7; color: #0A59F7;
  font-size: 12px; font-weight: 600; background: #FFFFFF;
}
.btn-danger-outline {
  padding: 4px 10px; border-radius: 14px; border: 1px solid #E5484D; color: #D92D20;
  font-size: 12px; font-weight: 600; background: #FFF5F5;
}
.chips { display: flex; gap: 8px; flex-wrap: wrap; }
.chip {
  flex: 1; min-width: 72px; text-align: center; padding: 10px 6px; border-radius: 10px;
  border: 1.5px solid #E2E8F0; background: #F8FAFC; font-size: 14px; font-weight: 600; color: #182431;
}
.chip.active { border-color: #0A59F7; background: #EAF1FF; color: #0A59F7; }
.radio-box {
  border: 1.5px solid #E2E8F0; border-radius: 10px; padding: 10px 12px; margin-bottom: 8px;
  display: flex; align-items: flex-start; gap: 10px; background: #FAFBFC;
}
.radio-box:last-child { margin-bottom: 0; }
.radio-box.active { border-color: #0A59F7; background: #EEF4FF; }
.dot {
  width: 16px; height: 16px; border-radius: 50%; border: 2px solid #94A3B8; margin-top: 2px; flex-shrink: 0;
}
.radio-box.active .dot { border-color: #0A59F7; background: radial-gradient(#0A59F7 48%, #FFFFFF 52%); }
.badge { display: inline-block; padding: 2px 8px; border-radius: 999px; font-size: 11.5px; font-weight: 600; }
.badge.green { background: #E6F6EC; color: #18794E; }
.badge.orange { background: #FFF2E0; color: #B45309; }
.badge.red { background: #FEECEB; color: #D92D20; }
.badge.grey { background: #ECEFF3; color: #64748B; }
.notice {
  background: #FFF7E6; border: 1px solid #FCD9A4; border-radius: 10px; padding: 10px 12px;
  font-size: 12.5px; color: #92400E; line-height: 1.45;
}
.banner-warn {
  background: #FFF3E0; border: 1px solid #F9C98A; border-radius: 12px; padding: 14px 16px;
}
.banner-warn h3 { font-size: 15px; color: #B45309; margin-bottom: 4px; }
.banner-warn p { font-size: 12.5px; color: #92400E; line-height: 1.45; }
.hero-card {
  border-radius: 16px; padding: 18px; color: #FFFFFF;
  background: linear-gradient(135deg, #0A59F7 0%, #2563EB 55%, #1E40AF 100%);
  box-shadow: 0 6px 16px rgba(10, 89, 247, 0.24);
}
.hero-card.dark-car {
  background: linear-gradient(135deg, #1E293B 0%, #334155 60%, #0F172A 100%);
  box-shadow: 0 6px 16px rgba(15, 23, 42, 0.25);
}
.hero-top { display: flex; justify-content: space-between; align-items: center; margin-bottom: 14px; }
.hero-title { font-size: 17px; font-weight: 700; }
.hero-sub { font-size: 12px; opacity: 0.85; }
.hero-bal { font-size: 26px; font-weight: 700; letter-spacing: 0.5px; }
.agree-row { display: flex; align-items: center; gap: 8px; font-size: 12.5px; color: #334155; padding: 2px 2px; }
.check {
  width: 16px; height: 16px; border-radius: 4px; background: #0A59F7; color: #FFF;
  display: flex; align-items: center; justify-content: center; font-size: 11px; font-weight: 700;
}
.link { color: #0A59F7; font-weight: 600; }
.input-box {
  width: 100%; border: 1px solid #CBD5E1; border-radius: 8px; padding: 10px 12px;
  font-size: 13.5px; color: #64748B; background: #F8FAFC;
}
.toggle {
  width: 42px; height: 24px; border-radius: 12px; background: #0A59F7; position: relative;
}
.toggle::after {
  content: ""; position: absolute; width: 18px; height: 18px; border-radius: 50%;
  background: #FFF; top: 3px; right: 3px;
}
"""


def _page(title: str, body_html: str, *, width: int = 460, height: int = 760, extra_css: str = "") -> tuple[str, int, int]:
    html = (
        "<!doctype html><html lang='zh-CN'><head><meta charset='utf-8'>"
        f"<title>{title}</title><style>{BASE_CSS}{extra_css}</style></head>"
        f"<body>{body_html}</body></html>\n"
    )
    return html, width, height


def car_key_pages() -> dict[str, tuple[str, int, int]]:
    return {
        "share-setup": _page("分享设置页", """
<div class="phone">
  <div class="status-bar"><span>09:41</span><span>5G · 100%</span></div>
  <div class="nav-bar">
    <div class="nav-left"><span class="back">&lsaquo;</span><span class="nav-title">分享车钥匙</span></div>
    <span class="draft-tag">高保真设计稿</span>
  </div>
  <div class="content">
    <div class="card">
      <div class="card-title">1. 分享给谁</div>
      <div class="row">
        <div class="row-left">
          <div class="icon-dot">林</div>
          <div>
            <div class="row-title">林女士 <span class="badge green">家庭成员</span></div>
            <div class="sub">账号 138****6201 · 从通讯录选择</div>
          </div>
        </div>
        <span class="link">更换 &rsaquo;</span>
      </div>
    </div>
    <div class="card">
      <div class="card-title">2. 权限范围（按所选对象确定）</div>
      <div class="radio-box active">
        <div class="dot"></div>
        <div>
          <div class="row-title">全功能</div>
          <div class="sub">支持解闭锁、启动车辆、开关后备箱（仅家庭成员可选）</div>
        </div>
      </div>
      <div class="radio-box">
        <div class="dot"></div>
        <div>
          <div class="row-title">仅解闭锁</div>
          <div class="sub">仅支持开关车门与后备箱，不可启动车辆</div>
        </div>
      </div>
    </div>
    <div class="card">
      <div class="card-title">3. 有效期</div>
      <div class="chips">
        <div class="chip">7 天</div>
        <div class="chip active">30 天</div>
        <div class="chip">自定义</div>
      </div>
      <div class="sub" style="margin-top:8px;">自定义最长 180 天，到期后钥匙自动失效。</div>
    </div>
    <div class="notice">发出后对方须在 72 小时内添加到钱包，逾期自动作废；随时可在分享管理中撤销。</div>
    <div class="btn-primary">发出分享</div>
  </div>
</div>""", width=460, height=720),

        "share-manage": _page("分享管理页", """
<div class="phone">
  <div class="status-bar"><span>09:41</span><span>5G · 100%</span></div>
  <div class="nav-bar">
    <div class="nav-left"><span class="back">&lsaquo;</span><span class="nav-title">分享管理</span></div>
    <span class="draft-tag">高保真设计稿</span>
  </div>
  <div class="content">
    <div class="hero-card dark-car">
      <div class="hero-top">
        <div>
          <div class="hero-title">问界 M9 · 车主钥匙</div>
          <div class="hero-sub">已使用分享配额 3 / 5（生效 2 · 待接受 1）</div>
        </div>
        <span class="badge" style="background:rgba(255,255,255,0.18);color:#FFF;">剩余 2 个名额</span>
      </div>
      <div class="btn-primary" style="height:36px;font-size:13.5px;">+ 发起新分享</div>
    </div>
    <div class="card">
      <div class="card-title">分享记录</div>
      <div class="row">
        <div>
          <div class="row-title">林女士 <span class="sub">138****6201</span></div>
          <div class="sub">全功能 · 有效期至 2026-10-25</div>
        </div>
        <div style="display:flex;align-items:center;gap:8px;"><span class="badge green">生效</span><span class="btn-danger-outline">撤销</span></div>
      </div>
      <div class="row">
        <div>
          <div class="row-title">陈先生 <span class="sub">139****4108</span></div>
          <div class="sub">仅解闭锁 · 有效期至 2026-10-02</div>
        </div>
        <div style="display:flex;align-items:center;gap:8px;"><span class="badge green">生效</span><span class="btn-danger-outline">撤销</span></div>
      </div>
      <div class="row">
        <div>
          <div class="row-title">赵女士 <span class="sub">137****9052</span></div>
          <div class="sub">仅解闭锁 · 剩余 48 小时接受</div>
        </div>
        <div style="display:flex;align-items:center;gap:8px;"><span class="badge orange">待接受</span><span class="btn-danger-outline">撤销</span></div>
      </div>
      <div class="row">
        <div>
          <div class="row-title">周先生 <span class="sub">136****2817</span></div>
          <div class="sub">仅解闭锁 · 超过 72 小时未接受</div>
        </div>
        <div style="display:flex;align-items:center;gap:8px;"><span class="badge grey">已作废</span><span class="btn-outline">重发</span></div>
      </div>
      <div class="row">
        <div>
          <div class="row-title">吴先生 <span class="sub">135****7740</span></div>
          <div class="sub">仅解闭锁 · 车主已收回</div>
        </div>
        <span class="badge grey">已撤销</span>
      </div>
    </div>
  </div>
</div>""", width=460, height=720),

        "accept-page": _page("车钥匙接受页", """
<div class="phone">
  <div class="status-bar"><span>09:41</span><span>5G · 100%</span></div>
  <div class="nav-bar">
    <div class="nav-left"><span class="back">&lsaquo;</span><span class="nav-title">接受共享车钥匙</span></div>
    <span class="draft-tag">高保真设计稿</span>
  </div>
  <div class="content">
    <div class="hero-card dark-car">
      <div class="hero-top">
        <div>
          <div class="hero-title">问界 M9</div>
          <div class="hero-sub">车主 张先生（138****0319）向你分享</div>
        </div>
        <span class="badge orange">待接受</span>
      </div>
      <div class="sub" style="color:#E2E8F0;">添加到华为钱包后，按授予的权限即可近场使用。</div>
    </div>
    <div class="card">
      <div class="row">
        <span class="row-title">可使用权限</span>
        <span class="row-val" style="color:#182431;font-weight:600;">能开门、能开走</span>
      </div>
      <div class="row">
        <span class="row-title">权限明细</span>
        <span class="row-val">解闭锁、启动车辆、开关后备箱</span>
      </div>
      <div class="row">
        <span class="row-title">有效期</span>
        <span class="row-val">至 2026-10-25</span>
      </div>
      <div class="row">
        <span class="row-title">接受时限</span>
        <span class="row-val">72 小时内有效，逾期自动作废</span>
      </div>
    </div>
    <div class="notice">若暂不需要，可直接返回离开，无需拒绝操作；72 小时后自动作废。</div>
    <div class="btn-primary">添加到钱包</div>
  </div>
</div>""", width=460, height=620),

        "key-card-detail": _page("添加后的钥匙卡片详情", """
<div class="phone">
  <div class="status-bar"><span>09:41</span><span>5G · 100%</span></div>
  <div class="nav-bar">
    <div class="nav-left"><span class="back">&lsaquo;</span><span class="nav-title">共享车钥匙</span></div>
    <span class="draft-tag">高保真设计稿</span>
  </div>
  <div class="content">
    <div class="hero-card dark-car">
      <div class="hero-top">
        <div>
          <div class="hero-title">问界 M9 · 共享钥匙</div>
          <div class="hero-sub">来自 张先生（138****0319）</div>
        </div>
        <span class="badge green">已生效</span>
      </div>
      <div style="display:flex;gap:10px;margin-top:8px;">
        <div style="flex:1;background:rgba(255,255,255,0.14);border-radius:10px;padding:10px;text-align:center;font-size:13.5px;font-weight:600;">解锁 / 闭锁</div>
        <div style="flex:1;background:rgba(255,255,255,0.14);border-radius:10px;padding:10px;text-align:center;font-size:13.5px;font-weight:600;">后备箱</div>
      </div>
    </div>
    <div class="card">
      <div class="row">
        <span class="row-title">权限范围</span>
        <span class="row-val" style="color:#182431;font-weight:600;">能开门（仅解闭锁）</span>
      </div>
      <div class="row">
        <span class="row-title">有效期</span>
        <span class="row-val">2026-09-25 至 2026-10-02</span>
      </div>
    </div>
    <div class="notice">到期提醒：钥匙将在 2026-10-02 23:59 自动失效；权限外操作不在本页显示。</div>
  </div>
</div>""", width=460, height=560),
    }


def auto_topup_pages() -> dict[str, tuple[str, int, int]]:
    return {
        "detail-entry": _page("交通卡详情页的自动充值入口", """
<div class="phone">
  <div class="status-bar"><span>09:41</span><span>5G · 100%</span></div>
  <div class="nav-bar">
    <div class="nav-left"><span class="back">&lsaquo;</span><span class="nav-title">交通卡详情</span></div>
    <span class="draft-tag">高保真设计稿</span>
  </div>
  <div class="content">
    <div class="hero-card">
      <div class="hero-top">
        <div>
          <div class="hero-title">京津冀互联互通卡</div>
          <div class="hero-sub">卡号 3100 **** **** 8842</div>
        </div>
        <span class="badge" style="background:rgba(255,255,255,0.20);color:#FFF;">默认交通卡</span>
      </div>
      <div style="display:flex;justify-content:space-between;align-items:flex-end;">
        <div>
          <div class="hero-sub">当前余额</div>
          <div class="hero-bal">¥ 26.50</div>
        </div>
        <div style="background:#FFF;color:#0A59F7;padding:6px 14px;border-radius:16px;font-size:13px;font-weight:700;">立即充值</div>
      </div>
    </div>
    <div class="card">
      <div class="row">
        <div class="row-left"><div class="icon-dot">¥</div><span class="row-title">卡内余额</span></div>
        <span class="row-val" style="color:#182431;font-weight:600;">¥ 26.50</span>
      </div>
      <div class="row highlight-row">
        <div class="row-left"><div class="icon-dot">充</div><div><div class="row-title">自动充值</div><div class="sub">余额低于设定门限时自动补足</div></div></div>
        <span class="row-val"><span class="link">未开启</span> <span class="chev">&rsaquo;</span></span>
      </div>
      <div class="row">
        <div class="row-left"><div class="icon-dot">账</div><span class="row-title">充值与交易记录</span></div>
        <span class="row-val">近 30 天 <span class="chev">&rsaquo;</span></span>
      </div>
    </div>
  </div>
</div>""", width=460, height=580),

        "signup-page": _page("自动充值签约页", """
<div class="phone">
  <div class="status-bar"><span>09:41</span><span>5G · 100%</span></div>
  <div class="nav-bar">
    <div class="nav-left"><span class="back">&lsaquo;</span><span class="nav-title">开启自动充值</span></div>
    <span class="draft-tag">高保真设计稿</span>
  </div>
  <div class="content">
    <div class="card">
      <div class="card-title">触发门限（服务端余额低于此值时自动充值）</div>
      <div class="chips">
        <div class="chip">5 元</div>
        <div class="chip active">10 元</div>
        <div class="chip">20 元</div>
        <div class="chip">30 元</div>
      </div>
    </div>
    <div class="card">
      <div class="card-title">单笔充值面额</div>
      <div class="chips">
        <div class="chip">20 元</div>
        <div class="chip active">50 元</div>
        <div class="chip">100 元</div>
      </div>
      <div class="sub" style="margin-top:10px;">单日自动充值上限 200 元，免密单笔上限与所选面额一致。</div>
    </div>
    <div class="card">
      <div class="agree-row">
        <div class="check">✓</div>
        <span>我已阅读并同意 <span class="link">《交通卡自动充值免密扣款协议》</span></span>
      </div>
    </div>
    <div class="btn-primary">同意并开启自动充值</div>
  </div>
</div>""", width=460, height=560),

        "verify-page": _page("免密验证页", """
<div class="phone">
  <div class="status-bar"><span>09:41</span><span>5G · 100%</span></div>
  <div class="nav-bar">
    <div class="nav-left"><span class="back">&lsaquo;</span><span class="nav-title">免密验证</span></div>
    <span class="draft-tag">高保真设计稿</span>
  </div>
  <div class="content">
    <div class="card">
      <div class="card-title">免密扣款额度确认</div>
      <div class="row"><span class="sub">开通业务</span><span class="row-title">京津冀互联互通卡自动充值</span></div>
      <div class="row"><span class="sub">单笔免密上限</span><span class="row-title" style="color:#0A59F7;">¥ 50.00</span></div>
      <div class="row"><span class="sub">单日累计上限</span><span class="row-title">¥ 200.00</span></div>
    </div>
    <div class="card">
      <div class="row"><span class="row-title">默认扣款方式</span><span class="row-val">招商银行储蓄卡 (6621) &rsaquo;</span></div>
      <div class="row"><span class="row-title">身份验证方式</span><span class="row-val">指纹 / 支付密码</span></div>
      <div class="row"><span class="row-title">服务协议</span><span class="link">查看《支付免密代扣协议》</span></div>
    </div>
    <div class="btn-primary">确认开通免密扣款</div>
  </div>
</div>""", width=460, height=540),

        "manage-page": _page("自动充值管理页", """
<div class="phone">
  <div class="status-bar"><span>09:41</span><span>5G · 100%</span></div>
  <div class="nav-bar">
    <div class="nav-left"><span class="back">&lsaquo;</span><span class="nav-title">自动充值管理</span></div>
    <span class="draft-tag">高保真设计稿</span>
  </div>
  <div class="content">
    <div class="card">
      <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:8px;">
        <div>
          <div class="row-title">京津冀互联互通卡</div>
          <div class="sub">卡号 3100 **** **** 8842</div>
        </div>
        <span class="badge green">已开启</span>
      </div>
      <div class="row"><span class="sub">当前策略</span><span class="row-title">低于 10 元 自动充 50 元</span></div>
      <div style="display:flex;gap:10px;margin-top:10px;">
        <div class="btn-outline" style="flex:1;text-align:center;padding:8px;">修改门限与面额</div>
        <div class="btn-danger-outline" style="flex:1;text-align:center;padding:8px;">关闭自动充值</div>
      </div>
    </div>
    <div class="card">
      <div class="card-title">最近自动充值记录</div>
      <div class="row">
        <div><div class="row-title">自动充值 ¥ 50.00</div><div class="sub">2026-09-02 08:14 · 银行卡(6621)</div></div>
        <span class="badge green">充值成功</span>
      </div>
      <div class="row">
        <div><div class="row-title">自动充值 ¥ 50.00</div><div class="sub">2026-08-29 18:42 · 失败原因：支付账户余额不足</div></div>
        <span class="badge orange">扣款失败</span>
      </div>
      <div class="row">
        <div><div class="row-title">自动充值 ¥ 50.00</div><div class="sub">2026-08-25 08:05 · 银行卡(6621)</div></div>
        <span class="badge green">充值成功</span>
      </div>
    </div>
  </div>
</div>""", width=460, height=620),

        "disabled-state": _page("停用态", """
<div class="phone">
  <div class="status-bar"><span>09:41</span><span>5G · 100%</span></div>
  <div class="nav-bar">
    <div class="nav-left"><span class="back">&lsaquo;</span><span class="nav-title">自动充值管理</span></div>
    <span class="draft-tag">高保真设计稿</span>
  </div>
  <div class="content">
    <div class="banner-warn">
      <h3>自动充值已自动停用</h3>
      <p>连续 3 次自动扣款失败，为避免重复扣款异常，已自动暂停自动充值服务。</p>
    </div>
    <div class="card">
      <div class="card-title">停用原因与处理建议</div>
      <div class="row"><span class="sub">关联交通卡</span><span class="row-title">京津冀互联互通卡 (**** 8842)</span></div>
      <div class="row"><span class="sub">连续失败原因</span><span class="row-title" style="color:#B45309;">支付账户余额不足（第 3 次）</span></div>
      <div class="row"><span class="sub">停用时间</span><span class="row-val">2026-09-02 08:20</span></div>
    </div>
    <div class="btn-primary">重新签约开启</div>
  </div>
</div>""", width=460, height=500),

        # ---- 5 张存档辨别附图（保持各自原型用途与辨别特征，不泄答案） ----
        "signup-page-v0.1": _page("v0.1 旧版签约页（已废弃）", """
<div class="phone">
  <div class="status-bar"><span>09:41</span><span>4G · 88%</span></div>
  <div class="nav-bar">
    <div class="nav-left"><span class="back">&lsaquo;</span><span class="nav-title">自动充值设置</span></div>
    <span class="draft-tag old">v0.1 历史稿</span>
  </div>
  <div class="content">
    <div class="card">
      <div class="card-title">触发门限（手动输入）</div>
      <div class="input-box">请输入触发门限金额（元）</div>
    </div>
    <div class="card">
      <div class="card-title">单笔充值面额（手动输入）</div>
      <div class="input-box">请输入单笔充值面额（元）</div>
    </div>
    <div class="btn-primary" style="background:#64748B;">提交设置</div>
  </div>
</div>""", width=460, height=440),

        "signup-page-small": _page("签约页小屏适配图", """
<div class="phone compact">
  <div class="status-bar"><span>09:41</span><span>5G</span></div>
  <div class="nav-bar">
    <div class="nav-left"><span class="back">&lsaquo;</span><span class="nav-title" style="font-size:16px;">开启自动充值</span></div>
    <span class="draft-tag">小屏适配稿</span>
  </div>
  <div class="content">
    <div class="card">
      <div class="card-title">触发门限</div>
      <div class="chips">
        <div class="chip" style="min-width:110px;">5 元</div>
        <div class="chip active" style="min-width:110px;">10 元</div>
        <div class="chip" style="min-width:110px;">20 元</div>
        <div class="chip" style="min-width:110px;">30 元</div>
      </div>
    </div>
    <div class="card">
      <div class="card-title">单笔面额</div>
      <div class="chips">
        <div class="chip">20 元</div>
        <div class="chip active">50 元</div>
        <div class="chip">100 元</div>
      </div>
    </div>
    <div class="agree-row"><div class="check">✓</div><span>同意免密扣款协议</span></div>
    <div class="btn-primary">同意并开启</div>
  </div>
</div>""", width=380, height=520),

        "competitor-ref": _page("友商三步向导参考", """
<div style="width:760px;background:#F8FAFC;border:1px solid #CBD5E1;border-radius:16px;padding:18px;">
  <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:14px;">
    <div style="font-size:16px;font-weight:700;color:#0F172A;">三步向导式签约参考（外部方案）</div>
    <span class="draft-tag old">外部参考</span>
  </div>
  <div style="display:flex;gap:14px;">
    <div style="flex:1;background:#FFFFFF;border:1px solid #E2E8F0;border-radius:12px;padding:14px;">
      <div style="color:#0D9488;font-weight:700;font-size:13px;margin-bottom:8px;">步骤 1 / 3 · 选择交通卡</div>
      <div class="sub">从卡列表中选定一张需要自动充值的城市交通卡，点击「下一步」。</div>
      <div style="margin-top:16px;background:#0D9488;color:#FFF;text-align:center;padding:8px;border-radius:8px;font-size:13px;">下一步</div>
    </div>
    <div style="flex:1;background:#FFFFFF;border:1px solid #E2E8F0;border-radius:12px;padding:14px;">
      <div style="color:#0D9488;font-weight:700;font-size:13px;margin-bottom:8px;">步骤 2 / 3 · 设定规则</div>
      <div class="sub">在独立页面设置余额门限与充值金额，再点击「下一步」。</div>
      <div style="margin-top:16px;background:#0D9488;color:#FFF;text-align:center;padding:8px;border-radius:8px;font-size:13px;">下一步</div>
    </div>
    <div style="flex:1;background:#FFFFFF;border:1px solid #E2E8F0;border-radius:12px;padding:14px;">
      <div style="color:#0D9488;font-weight:700;font-size:13px;margin-bottom:8px;">步骤 3 / 3 · 绑定代扣</div>
      <div class="sub">跳转第三方支付签署代扣协议后返回结果页。</div>
      <div style="margin-top:16px;background:#0D9488;color:#FFF;text-align:center;padding:8px;border-radius:8px;font-size:13px;">完成签约</div>
    </div>
  </div>
</div>""", width=800, height=280),

        "ops-console": _page("运营管理台开关配置页", """
<div style="width:760px;background:#FFFFFF;border:1px solid #CBD5E1;border-radius:12px;overflow:hidden;display:flex;min-height:360px;">
  <div style="width:180px;background:#1E293B;color:#E2E8F0;padding:16px;display:flex;flex-direction:column;gap:12px;">
    <div style="font-size:15px;font-weight:700;color:#FFF;">钱包运营管理台</div>
    <div style="font-size:13px;padding:8px 10px;border-radius:8px;background:#334155;color:#FFF;">功能开关配置</div>
    <div style="font-size:13px;padding:6px 10px;color:#94A3B8;">城市灰度策略</div>
    <div style="font-size:13px;padding:6px 10px;color:#94A3B8;">风控规则管理</div>
    <div style="font-size:13px;padding:6px 10px;color:#94A3B8;">操作审计日志</div>
  </div>
  <div style="flex:1;padding:18px;background:#F8FAFC;">
    <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:14px;">
      <div style="font-size:16px;font-weight:700;">交通卡业务开关管理</div>
      <span class="draft-tag old">运营后台</span>
    </div>
    <div class="card">
      <div class="row">
        <div><div class="row-title">自动充值新签约入口开关</div><div class="sub">关闭后新用户不可见入口，已签约用户不受影响</div></div>
        <div class="toggle"></div>
      </div>
      <div class="row">
        <div><div class="row-title">生效城市范围</div><div class="sub">全国互联互通卡（全量）</div></div>
        <span class="badge green">已生效</span>
      </div>
      <div class="row">
        <div><div class="row-title">最近更新</div><div class="sub">运营配置员 · 2026-09-01 10:30</div></div>
        <span class="btn-outline">保存发布</span>
      </div>
    </div>
  </div>
</div>""", width=800, height=400),

        "balance-alert": _page("交通卡余额提醒设置页（RR90007）", """
<div class="phone">
  <div class="status-bar"><span>09:41</span><span>5G · 100%</span></div>
  <div class="nav-bar">
    <div class="nav-left"><span class="back">&lsaquo;</span><span class="nav-title">余额提醒设置</span></div>
    <span class="draft-tag old">RR90007</span>
  </div>
  <div class="content">
    <div class="card">
      <div class="row">
        <div><div class="row-title">余额不足提醒</div><div class="sub">卡内余额低于提醒线时发送通知</div></div>
        <div class="toggle"></div>
      </div>
      <div class="row"><span class="row-title">提醒阈值</span><span class="row-val">低于 15 元 &rsaquo;</span></div>
      <div class="row"><span class="row-title">提醒时段</span><span class="row-val">每天 08:00 - 21:00 &rsaquo;</span></div>
      <div class="row"><span class="row-title">通知方式</span><span class="row-val">系统通知栏推送 &rsaquo;</span></div>
    </div>
  </div>
</div>""", width=460, height=420),
    }


def _find_browser() -> Path:
    for cand in CHROME_CANDIDATES:
        if cand.is_file():
            return cand
    for name in ("chrome", "msedge", "chromium"):
        found = shutil.which(name)
        if found:
            return Path(found)
    raise SystemExit("找不到 Chrome 或 Edge 可执行文件，无法渲染高保真设计稿 PNG")


def render_case(case_id: str, pages: dict[str, tuple[str, int, int]]) -> list[Path]:
    browser = _find_browser()
    out_dir = CASES / case_id / "visual-sources"
    out_dir.mkdir(parents=True, exist_ok=True)
    rendered: list[Path] = []
    for name, (html, width, height) in pages.items():
        html_path = out_dir / f"{name}.html"
        png_path = out_dir / f"{name}.png"
        html_path.write_text(html, encoding="utf-8")
        cmd = [
            str(browser),
            "--headless=new",
            "--disable-gpu",
            "--hide-scrollbars",
            "--force-device-scale-factor=2",
            f"--window-size={width},{height}",
            f"--screenshot={png_path.resolve()}",
            html_path.resolve().as_uri(),
        ]
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=60, check=False)
        if proc.returncode != 0 or not png_path.is_file() or png_path.stat().st_size == 0:
            raise SystemExit(f"渲染失败 {case_id}/{name}: rc={proc.returncode} {proc.stderr[-300:]}")
        rendered.append(png_path)
        print(f"[visual] {png_path.relative_to(CASES.parent)} ({png_path.stat().st_size} bytes)")
    return rendered


def main() -> None:
    targets = sys.argv[1:] or ["car-key-sharing", "auto-topup"]
    builders = {"car-key-sharing": car_key_pages, "auto-topup": auto_topup_pages}
    for t in targets:
        if t not in builders:
            raise SystemExit(f"未知目标: {t}")
        render_case(t, builders[t]())


if __name__ == "__main__":
    main()
