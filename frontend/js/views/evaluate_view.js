window.SB_VIEWS = window.SB_VIEWS || {};
window.SB_VIEWS["evaluate-view"] = {
  template: `
  <div class="panel">
    <h2>在线求值</h2>
    <p class="lead">给定屏幕与时刻，计算应播内容（覆盖优先）。求值只认正式发布，影子（待升正/已升正）一律不生效。</p>
    <div class="row-form">
      <input v-model.number="screen_id" type="number" placeholder="屏幕ID" />
      <input v-model="now_hm" placeholder="HH:MM" />
      <input v-model="weekday" placeholder="星期1-7" />
      <button class="primary" @click="run">求值</button>
    </div>
    <div v-if="result" style="margin-bottom:10px;">
      <span class="badge" :class="sourceBadge(result.source)">{{ sourceLabel(result.source) }}</span>
      <span style="margin-left:8px;color:var(--muted);">{{ result.reason || defaultReason(result.source) }}</span>
    </div>
    <pre style="white-space:pre-wrap;background:#0d1828;padding:12px;border-radius:10px;">{{ resultText }}</pre>
    <p class="err" v-if="error">{{ error }}</p>
  </div>`,
  data() {
    return { screen_id: 1, now_hm: "10:30", weekday: "1", result: null, resultText: "", error: "" };
  },
  methods: {
    sourceLabel(source) {
      return {
        publication: "正式发布生效",
        override: "单屏覆盖生效",
        empty: "空屏（无正式发布）",
      }[source] || source;
    },
    sourceBadge(source) {
      if (source === "publication" || source === "override") return "";
      if (source === "empty") return "warn";
      return "bad";
    },
    defaultReason(source) {
      if (source === "publication") return "按正式版本与时段窗求值";
      if (source === "override") return "覆盖优先于正式发布";
      return "";
    },
    async run() {
      this.error = "";
      try {
        const r = await SB.api("/api/evaluate/screen", {
          method: "POST",
          body: JSON.stringify({ screen_id: this.screen_id, now_hm: this.now_hm, weekday: this.weekday })
        });
        this.result = r;
        this.resultText = JSON.stringify(r, null, 2);
      } catch (e) { this.error = e.message; }
    }
  }
};
