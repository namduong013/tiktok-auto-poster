/**
 * Cloudflare Worker Cron Trigger — bộ đếm từng phút (* * * * *) kích hoạt đúng giờ Việt Nam (UTC+7)
 * Gọi thẳng GitHub REST API workflow_dispatch để bỏ qua hàng đợi cron trễ của GitHub Actions.
 *
 * Lịch chạy hàng ngày (Giờ Việt Nam UTC+7):
 * - 07:30 (+ chạy bù 07:37) -> TikTok Inbox Draft 5 ảnh (tiktok-auto-poster / post-tiktok.yml)
 * - 12:45 (+ chạy bù 12:52) -> Threads Carousel 5 ảnh (threads-auto-poster / post-threads-5img.yml)
 * - 19:16 (+ chạy bù 19:23) -> Threads Fun 1 ảnh (threads-auto-poster / post-threads.yml)
 */

const VN_SCHEDULE_MAP = {
  "07:30": { key: "tiktok", repo: "namduong013/tiktok-auto-poster", workflow: "post-tiktok.yml", label: "TikTok Draft 07:30 VN" },
  "07:37": { key: "tiktok-retry", repo: "namduong013/tiktok-auto-poster", workflow: "post-tiktok.yml", label: "TikTok Draft 07:37 VN (retry)" },
  "12:45": { key: "threads-5img", repo: "namduong013/threads-auto-poster", workflow: "post-threads-5img.yml", label: "Threads 5-Image Carousel 12:45 VN" },
  "12:52": { key: "threads-5img-retry", repo: "namduong013/threads-auto-poster", workflow: "post-threads-5img.yml", label: "Threads 5-Image Carousel 12:52 VN (retry)" },
  "19:16": { key: "threads-1img", repo: "namduong013/threads-auto-poster", workflow: "post-threads.yml", label: "Threads Single Post 19:16 VN" },
  "19:23": { key: "threads-1img-retry", repo: "namduong013/threads-auto-poster", workflow: "post-threads.yml", label: "Threads Single Post 19:23 VN (retry)" },
};

function getVnTimeKey(epochMs) {
  const vnDate = new Date(epochMs + 7 * 3600 * 1000);
  const hh = String(vnDate.getUTCHours()).padStart(2, "0");
  const mm = String(vnDate.getUTCMinutes()).padStart(2, "0");
  return `${hh}:${mm}`;
}

async function dispatchWorkflow(token, target, dryRun = "false") {
  const url = `https://api.github.com/repos/${target.repo}/actions/workflows/${target.workflow}/dispatches`;
  const resp = await fetch(url, {
    method: "POST",
    headers: {
      Authorization: `Bearer ${token}`,
      Accept: "application/vnd.github+json",
      "X-GitHub-Api-Version": "2022-11-28",
      "Content-Type": "application/json",
      "User-Agent": "onvisa-social-cron/1.2",
    },
    body: JSON.stringify({
      ref: "main",
      inputs: { dry_run: dryRun },
    }),
  });

  if (resp.status !== 204) {
    const errText = await resp.text();
    console.error(JSON.stringify({ level: "error", event: "workflow_dispatch_failed", label: target.label, repo: target.repo, status: resp.status, detail: errText.slice(0, 500) }));
    throw new Error(`GitHub dispatch HTTP ${resp.status}: ${errText.slice(0, 300)}`);
  }

  console.log(JSON.stringify({ level: "info", event: "workflow_dispatched", label: target.label, repo: target.repo, workflow: target.workflow, dry_run: dryRun, dispatched_at: new Date().toISOString() }));
}

export default {
  async scheduled(controller, env, ctx) {
    const ts = controller.scheduledTime || Date.now();
    const vnHm = getVnTimeKey(ts);
    console.log(JSON.stringify({ level: "info", event: "cron_tick", cron: controller.cron, vn_time: vnHm, scheduled_iso: new Date(ts).toISOString() }));

    if (!env.GITHUB_PAT) {
      console.error(JSON.stringify({ level: "error", event: "missing_github_pat" }));
      return;
    }

    const target = VN_SCHEDULE_MAP[vnHm];
    if (!target) {
      return;
    }
    await dispatchWorkflow(env.GITHUB_PAT, target, "false");
  },

  async fetch(request, env) {
    const url = new URL(request.url);
    const checkKey = url.searchParams.get("dry_run_check");
    if (checkKey && env.GITHUB_PAT) {
      const target = Object.values(VN_SCHEDULE_MAP).find((t) => t.key === checkKey);
      if (!target) {
        return Response.json({ ok: false, error: "unknown_key" }, { status: 404 });
      }
      await dispatchWorkflow(env.GITHUB_PAT, target, "true");
      return Response.json({ ok: true, dispatched_dry_run: target });
    }

    return Response.json({
      service: "onvisa-social-cron",
      version: "1.2",
      ok: true,
      vn_now: getVnTimeKey(Date.now()),
      github_pat_configured: Boolean(env.GITHUB_PAT),
      schedules: VN_SCHEDULE_MAP,
    });
  },
};
