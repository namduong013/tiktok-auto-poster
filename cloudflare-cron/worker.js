/**
 * Cloudflare Worker Cron Trigger — kích hoạt đúng giờ 100% (sai số < 3 giây)
 * Gọi thẳng GitHub REST API workflow_dispatch để bỏ qua hàng đợi cron trễ 4-6 tiếng của GitHub Actions.
 *
 * Lịch chạy (UTC -> Giờ Việt Nam UTC+7):
 * - 30 0 * * *  (07:30 sáng VN) -> namduong013/tiktok-auto-poster (post-tiktok.yml)
 * - 37 0 * * *  (07:37 sáng VN) -> chạy bù dự phòng TikTok (tự skip nếu 07:30 đã gửi)
 * - 16 12 * * * (19:16 tối VN)  -> namduong013/threads-auto-poster (post-threads.yml)
 * - 23 12 * * * (19:23 tối VN)  -> chạy bù dự phòng Threads (tự skip nếu 19:16 đã đăng)
 */

const CRON_TARGETS = {
  "30 0 * * *": {
    repo: "namduong013/tiktok-auto-poster",
    workflow: "post-tiktok.yml",
    label: "TikTok Draft 07:30 VN",
  },
  "37 0 * * *": {
    repo: "namduong013/tiktok-auto-poster",
    workflow: "post-tiktok.yml",
    label: "TikTok Draft 07:37 VN (retry)",
  },
  "16 12 * * *": {
    repo: "namduong013/threads-auto-poster",
    workflow: "post-threads.yml",
    label: "Threads Post 19:16 VN",
  },
  "23 12 * * *": {
    repo: "namduong013/threads-auto-poster",
    workflow: "post-threads.yml",
    label: "Threads Post 19:23 VN (retry)",
  },
};

async function dispatchWorkflow(token, target) {
  const url = `https://api.github.com/repos/${target.repo}/actions/workflows/${target.workflow}/dispatches`;
  const resp = await fetch(url, {
    method: "POST",
    headers: {
      Authorization: `Bearer ${token}`,
      Accept: "application/vnd.github+json",
      "X-GitHub-Api-Version": "2022-11-28",
      "Content-Type": "application/json",
      "User-Agent": "onvisa-social-cron/1.0",
    },
    body: JSON.stringify({
      ref: "main",
      inputs: { dry_run: "false" },
    }),
  });

  if (resp.status !== 204) {
    const errText = await resp.text();
    console.error(
      JSON.stringify({
        level: "error",
        event: "workflow_dispatch_failed",
        label: target.label,
        repo: target.repo,
        status: resp.status,
        detail: errText.slice(0, 500),
      })
    );
    throw new Error(`GitHub dispatch HTTP ${resp.status}: ${errText.slice(0, 300)}`);
  }

  console.log(
    JSON.stringify({
      level: "info",
      event: "workflow_dispatched",
      label: target.label,
      repo: target.repo,
      workflow: target.workflow,
      dispatched_at: new Date().toISOString(),
    })
  );
}

export default {
  async scheduled(controller, env, ctx) {
    if (!env.GITHUB_PAT) {
      console.error(JSON.stringify({ level: "error", event: "missing_github_pat" }));
      return;
    }
    const target = CRON_TARGETS[controller.cron];
    if (!target) {
      console.warn(JSON.stringify({ level: "warn", event: "unmapped_cron", cron: controller.cron }));
      return;
    }
    await dispatchWorkflow(env.GITHUB_PAT, target);
  },

  async fetch(request, env) {
    return Response.json({
      service: "onvisa-social-cron",
      ok: true,
      github_pat_configured: Boolean(env.GITHUB_PAT),
      schedules: Object.entries(CRON_TARGETS).map(([cron, t]) => ({ cron, ...t })),
    });
  },
};
