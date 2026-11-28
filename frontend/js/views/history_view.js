window.SB_VIEWS = window.SB_VIEWS || {};
window.SB_VIEWS["history-view"] = {
  template: `
  <div class="panel">
    <h2>变更历史</h2>
    <p class="lead">发布、撤屏、覆盖与台账变更同源可追溯；影子升正争用落败只留痕、不落正式。</p>
    <div class="row-form">
      <select v-model="action" @change="reload">
        <option value="">全部动作</option>
        <option value="promote_shadow">影子升正</option>
        <option value="promote_denied">升正争用落败（只留痕）</option>
        <option value="publish_official">正式发布</option>
        <option value="create">草案创建</option>
      </select>
    </div>
    <table>
      <thead><tr><th>ID</th><th>实体</th><th>动作</th><th>详情</th><th>操作者</th></tr></thead>
      <tbody>
        <tr v-for="h in items" :key="h.id">
          <td>{{ h.id }}</td><td>{{ h.entity_kind }}#{{ h.entity_id }}</td>
          <td><span class="badge" :class="actionBadge(h.action)">{{ actionLabel(h.action) }}</span></td>
          <td>{{ h.detail }}</td><td>{{ h.actor }}</td>
        </tr>
      </tbody>
    </table>
  </div>`,
  data() { return { items: [], action: "" }; },
  async mounted() { await this.reload(); },
  methods: {
    actionLabel(a) {
      return {
        promote_shadow: "影子升正",
        promote_denied: "争用落败",
        publish_official: "正式发布",
        create: "草案创建",
      }[a] || a;
    },
    actionBadge(a) {
      if (a === "promote_denied") return "bad";
      if (a === "promote_shadow") return "";
      return "warn";
    },
    async reload() {
      const qs = this.action ? ("?action=" + encodeURIComponent(this.action)) : "";
      this.items = (await SB.api("/api/history" + qs)).items;
    }
  }
};
