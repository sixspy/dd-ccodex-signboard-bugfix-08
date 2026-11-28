window.SB_VIEWS = window.SB_VIEWS || {};
window.SB_VIEWS["screens-view"] = {
  template: `
  <div class="panel">
    <h2>屏幕台账</h2>
    <p class="lead">物理终端绑定分区、分辨率与在线状态；正式版本列即在线求值唯一认账的来源。</p>
    <table>
      <thead><tr><th>编码</th><th>标题</th><th>分区</th><th>分辨率</th><th>状态</th><th>风险</th><th>正式版本</th></tr></thead>
      <tbody>
        <tr v-for="s in items" :key="s.id">
          <td>{{ s.code }}</td><td>{{ s.title }}</td><td>{{ s.zone_title }}</td>
          <td>{{ s.resolution }}</td>
          <td><span class="badge" :class="s.status==='online'?'':(s.status==='maintenance'?'bad':'warn')">{{ s.status_label }}</span></td>
          <td>{{ s.risk_level }}</td>
          <td><span v-if="s.official_version" class="badge">v{{ s.official_version }}</span><span v-else class="badge warn">无正式</span></td>
        </tr>
      </tbody>
    </table>
  </div>`,
  data() { return { items: [] }; },
  async mounted() {
    const screens = (await SB.api("/api/screens")).items;
    const official = (await SB.api("/api/publish/official")).items;
    const versionByScreen = {};
    official.forEach((p) => { versionByScreen[p.screen_id] = p.version; });
    this.items = screens.map((s) => ({ ...s, official_version: versionByScreen[s.id] || null }));
  }
};
