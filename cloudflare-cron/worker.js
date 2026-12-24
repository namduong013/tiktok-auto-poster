/**
 * Cloudflare Worker Cron Trigger — kích hoạt đúng giờ 100% (sai số < 3 giây)
 * Gọi thẳng GitHub REST API workflow_dispatch để bỏ qua hàng đợi cron trễ của GitHub Actions.
 *
 * Lịch chạy hàng ngày (UTC -> Giờ Việt Nam UTC+7):
 * - 30 0 * * *  (07:30 sáng VN) -> TikTok Inbox Draft 5 ảnh (tiktok-auto-poster / post-tiktok.yml)
 * - 37 0 * * *  (07:37 sáng VN) -> Chạy bù dự phòng TikTok (tự skip nếu 07:30 đã gửi)
 * - 45 4 * * *  (11:45 trưa VN) -> Threads Carousel 5 ảnh (threads-auto-poster / post-threads-5img.yml)
 * - 52 4 * * *  (11:52 trưa VN) -> Chạy bù dự phòng Threads 5 ảnh (tự skip nếu 11:45 đã đăng)
 * - 16 12 * * * (19:16 tối VN)  -> Threads Fun 1 ảnh (threads-auto-poster / post-threads.yml)
 */

const CRON_TARGETS = {
  "30 0 * * *": {
    key: "tiktok",
    repo: "namduong013/tiktok-auto-poster",
    workflow: "post-tiktok.yml",
    label: "TikTok Draft 07:30 VN",
  },
  "37 0 * * *": {
    key: "tiktok-retry",
    repo: "namduong013/tiktok-auto-poster",
    workflow: "post-tiktok.yml",
    label: "TikTok Draft 07:37 VN (retry)",
  },
  "45 4 * * *": {
    key: "threads-5img",
    repo: "namduong013/threads-auto-poster",
    workflow: "post-threads-5img.yml",
    label: "Threads 5-Image Carousel 11:45 VN",
  },
  "52 4 * * *": {
    key: "threads-5img-retry",
    repo: "namduong013/threads-auto-poster",
    workflow: "post-threads-5img.yml",
    label: "Threads 5-Image Carousel 11:52 VN (retry)",
  },
  "16 12 * * *": {
    key: "threads-1img",
    repo: "namduong013/threads-auto-poster",
    workflow: "post-threads.yml",
    label: "Threads Single Post 19:16 VN",
  },
};

async function dispatchWorkflow(token, target, dryRun = "false") {
  const url = `https://api.github.com/repos/${target.repo}/actions/workflows/${target.workflow}/dispatches`;
  const resp = await fetch(url, {
    method: "POST",
    headers: {
      Authorization: `Bearer ${token}`,
      Accept: "application/vnd.github+json",
      "X-GitHub-Api-Version": "2022-11-28",
      "Content-Type": "application/json",
      "User-Agent": "onvisa-social-cron/1.1",
    },
    body: JSON.stringify({
      ref: "main",
      inputs: { dry_run: dryRun },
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
      dry_run: dryRun,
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
    await dispatchWorkflow(env.GITHUB_PAT, target, "false");
  },

  async fetch(request, env) {
    const url = new URL(request.url);
    const checkKey = url.searchParams.get("dry_run_check");
    if (checkKey && env.GITHUB_PAT) {
      const target = Object.values(CRON_TARGETS).find((t) => t.key === checkKey);
      if (!target) {
        return Response.json({ ok: false, error: "unknown_key" }, { status: 404 });
      }
      await dispatchWorkflow(env.GITHUB_PAT, target, "true");
      return Response.json({ ok: true, dispatched_dry_run: target });
    }

    return Response.json({
      service: "onvisa-social-cron",
      ok: true,
      github_pat_configured: Boolean(env.GITHUB_PAT),
      schedules: Object.entries(CRON_TARGETS).map(([cron, t]) => ({ cron, ...t })),
    });
  },
};
