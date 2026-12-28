<script setup lang="ts">
import { computed, onMounted, ref, watch } from "vue";
import { api } from "../api/client";
import type {
  AIProviderItem,
  AutoReplyItem,
  BannedWordItem,
  GroupItem,
  GroupSettings,
} from "../types";

type TabKey =
  | "audit"
  | "verify"
  | "welcome"
  | "banword"
  | "reply"
  | "antispam"
  | "ai";

const groups = ref<GroupItem[]>([]);
const selectedKey = ref("");
const groupName = ref("");
const settings = ref<GroupSettings | null>(null);
const activeTab = ref<TabKey>("audit");
const toast = ref<{ msg: string; error?: boolean } | null>(null);
const saving = ref(false);
const aiProviders = ref<AIProviderItem[]>([]);

// Keyword string helpers
const acceptKwText = ref("");
const rejectKwText = ref("");
const linkWhitelistText = ref("");

// Banned words
const bannedWords = ref<BannedWordItem[]>([]);
const newBw = ref({ pattern: "", match_mode: "contains", action_override: "" });
const batchBwText = ref("");

// Auto replies
const autoReplies = ref<AutoReplyItem[]>([]);
const newReply = ref({
  name: "",
  triggers: "",
  reply_template: "",
  match_mode: "contains",
  priority: 10,
  cooldown_sec: 5,
  delete_trigger: false,
  auto_delete_sec: 0,
});

function showToast(msg: string, error = false) {
  toast.value = { msg, error };
  setTimeout(() => (toast.value = null), 3000);
}

async function loadGroups() {
  const data = await api.listGroups();
  groups.value = data.items;
  if (!selectedKey.value && groups.value.length > 0) {
    selectedKey.value = groups.value[0].group_key;
  }
  try {
    const prov = await api.listAIProviders();
    aiProviders.value = prov.items;
  } catch {
    // ignore
  }
}

async function syncGroups() {
  try {
    const res = await api.syncGroups();
    showToast(`已从在线 Bot 同步 ${res.synced} 个群`);
    await loadGroups();
  } catch (e) {
    showToast(e instanceof Error ? e.message : "同步失败", true);
  }
}

async function loadSelectedGroup() {
  if (!selectedKey.value) return;
  try {
    const g = await api.getGroup(selectedKey.value);
    groupName.value = g.group_name;
    settings.value = g.settings;
    acceptKwText.value = g.settings.join_audit.accept_keywords.join("\n");
    rejectKwText.value = g.settings.join_audit.reject_keywords.join("\n");
    linkWhitelistText.value = g.settings.anti_spam.link_whitelist.join("\n");
    const [bw, ar] = await Promise.all([
      api.listBannedWords(selectedKey.value, true),
      api.listAutoReplies(selectedKey.value, true),
    ]);
    bannedWords.value = bw.items;
    autoReplies.value = ar.items;
  } catch (e) {
    showToast(e instanceof Error ? e.message : "加载群配置失败", true);
  }
}

watch(selectedKey, loadSelectedGroup);
onMounted(loadGroups);

async function saveSettings() {
  if (!selectedKey.value || !settings.value) return;
  saving.value = true;
  try {
    settings.value.join_audit.accept_keywords = acceptKwText.value
      .split(/\r?\n/)
      .map((s) => s.trim())
      .filter(Boolean);
    settings.value.join_audit.reject_keywords = rejectKwText.value
      .split(/\r?\n/)
      .map((s) => s.trim())
      .filter(Boolean);
    settings.value.anti_spam.link_whitelist = linkWhitelistText.value
      .split(/\r?\n/)
      .map((s) => s.trim())
      .filter(Boolean);
    await api.updateGroupSettings(
      selectedKey.value,
      settings.value,
      groupName.value
    );
    showToast("群配置已保存并即时生效");
  } catch (e) {
    showToast(e instanceof Error ? e.message : "保存失败", true);
  } finally {
    saving.value = false;
  }
}

const welcomePreview = computed(() => {
  if (!settings.value) return "";
  return settings.value.welcome.template
    .replaceAll("{at}", "@新成员")
    .replaceAll("{user_name}", "小明")
    .replaceAll("{user_id}", "12345678")
    .replaceAll("{group_name}", groupName.value || selectedKey.value)
    .replaceAll("{group_id}", selectedKey.value.split(":")[1] || "");
});

function insertWelcomeVar(v: string) {
  if (!settings.value) return;
  settings.value.welcome.template += v;
}

function addQaRule(target: "audit" | "verify") {
  if (!settings.value) return;
  const list =
    target === "audit"
      ? settings.value.join_audit.qa_rules
      : settings.value.verification.qa_pool;
  list.push({ question: "", expected_answers: [], match_mode: "contains" });
}

function updateQaAnswers(
  rule: { expected_answers: string[] },
  raw: string
) {
  rule.expected_answers = raw
    .split("|")
    .map((s) => s.trim())
    .filter(Boolean);
}

function addEscalationStep() {
  if (!settings.value) return;
  settings.value.punishment.escalation_steps.push({
    count: 3,
    action: "mute",
    duration_sec: 3600,
  });
}

async function addBannedWord() {
  if (!selectedKey.value || !newBw.value.pattern.trim()) return;
  try {
    await api.addBannedWord(selectedKey.value, {
      pattern: newBw.value.pattern.trim(),
      match_mode: newBw.value.match_mode,
      action_override: newBw.value.action_override || null,
    });
    newBw.value.pattern = "";
    const bw = await api.listBannedWords(selectedKey.value, true);
    bannedWords.value = bw.items;
    showToast("已添加违禁词");
  } catch (e) {
    showToast(e instanceof Error ? e.message : "添加失败", true);
  }
}

async function batchImportBannedWords() {
  if (!selectedKey.value || !batchBwText.value.trim()) return;
  const patterns = batchBwText.value
    .split(/\r?\n/)
    .map((s) => s.trim())
    .filter(Boolean);
  try {
    const res = await api.batchAddBannedWords(selectedKey.value, {
      patterns,
      match_mode: newBw.value.match_mode,
      action_override: newBw.value.action_override || null,
    });
    batchBwText.value = "";
    const bw = await api.listBannedWords(selectedKey.value, true);
    bannedWords.value = bw.items;
    showToast(`批量导入完成，新增 ${res.created} 条`);
  } catch (e) {
    showToast(e instanceof Error ? e.message : "导入失败", true);
  }
}

async function deleteBannedWord(id: number) {
  await api.deleteBannedWord(id);
  const bw = await api.listBannedWords(selectedKey.value, true);
  bannedWords.value = bw.items;
  showToast("已删除违禁词");
}

async function addAutoReply() {
  if (!selectedKey.value || !newReply.value.name.trim()) return;
  const triggers = newReply.value.triggers
    .split("|")
    .map((s) => s.trim())
    .filter(Boolean);
  if (!triggers.length) {
    showToast("请至少填写一个触发词", true);
    return;
  }
  try {
    await api.addAutoReply(selectedKey.value, {
      ...newReply.value,
      triggers,
    });
    newReply.value.name = "";
    newReply.value.triggers = "";
    newReply.value.reply_template = "";
    const ar = await api.listAutoReplies(selectedKey.value, true);
    autoReplies.value = ar.items;
    showToast("已添加自动回复规则");
  } catch (e) {
    showToast(e instanceof Error ? e.message : "添加失败", true);
  }
}

async function toggleAutoReply(item: AutoReplyItem) {
  await api.updateAutoReply(item.id, { enabled: !item.enabled });
  item.enabled = !item.enabled;
}

async function deleteAutoReply(id: number) {
  await api.deleteAutoReply(id);
  const ar = await api.listAutoReplies(selectedKey.value, true);
  autoReplies.value = ar.items;
  showToast("已删除自动回复");
}

const manualGroupKey = ref("");
async function createManualGroup() {
  const key = manualGroupKey.value.trim();
  if (!key) return;
  selectedKey.value = key;
  manualGroupKey.value = "";
  await loadSelectedGroup();
  await loadGroups();
}
</script>

<template>
  <div>
    <div class="page-header">
      <div>
        <h1 class="page-title">分群配置</h1>
        <p class="page-subtitle">统一管理进群审核、验证、欢迎语、违禁词、自动回复与反垃圾惩罚策略</p>
      </div>
      <div class="row-gap">
        <select v-model="selectedKey" class="select" style="min-width: 240px">
          <option v-for="g in groups" :key="g.group_key" :value="g.group_key">
            {{ g.group_name || g.group_id }} ({{ g.adapter }})
          </option>
        </select>
        <button class="btn btn-secondary" @click="syncGroups">同步群列表</button>
        <button
          class="btn btn-primary"
          :disabled="!settings || saving"
          @click="saveSettings"
        >
          {{ saving ? "保存中..." : "保存配置" }}
        </button>
      </div>
    </div>

    <div v-if="!groups.length" class="card">
      <h3>暂无群组记录</h3>
      <p class="page-subtitle" style="margin-bottom: 12px">
        请点击「同步群列表」，或手动输入 group_key（格式如 <code>OneBot V11:123456</code> 或 <code>QQ:GROUP_OPENID</code>）：
      </p>
      <div class="row-gap">
        <input
          v-model="manualGroupKey"
          class="input"
          placeholder="OneBot V11:123456"
          style="min-width: 260px"
        />
        <button class="btn btn-primary" @click="createManualGroup">创建并配置</button>
      </div>
    </div>

    <template v-if="settings">
      <div class="tabs">
        <button :class="['tab', { active: activeTab === 'audit' }]" @click="activeTab = 'audit'">
          入群预审
        </button>
        <button :class="['tab', { active: activeTab === 'verify' }]" @click="activeTab = 'verify'">
          进群验证
        </button>
        <button :class="['tab', { active: activeTab === 'welcome' }]" @click="activeTab = 'welcome'">
          进群欢迎
        </button>
        <button :class="['tab', { active: activeTab === 'banword' }]" @click="activeTab = 'banword'">
          违禁词库 ({{ bannedWords.length }})
        </button>
        <button :class="['tab', { active: activeTab === 'reply' }]" @click="activeTab = 'reply'">
          自动回复 ({{ autoReplies.length }})
        </button>
        <button :class="['tab', { active: activeTab === 'antispam' }]" @click="activeTab = 'antispam'">
          反垃圾与惩罚
        </button>
        <button :class="['tab', { active: activeTab === 'ai' }]" @click="activeTab = 'ai'">
          AI 智能群管
        </button>
      </div>

      <!-- 1. Join Audit -->
      <div v-show="activeTab === 'audit'" class="card">
        <h3>入群申请预审（Pre-Join Audit）</h3>
        <div class="form-grid" style="margin-bottom: 14px">
          <label class="switch-row">
            <input v-model="settings.join_audit.enabled" type="checkbox" />
            启用入群申请预审
          </label>
          <label class="switch-row">
            <input v-model="settings.join_audit.reject_bots" type="checkbox" />
            自动拒绝 Bot 账号申请
          </label>
          <label class="switch-row">
            <input v-model="settings.join_audit.auto_reject_empty_comment" type="checkbox" />
            空附言增加高风险分
          </label>
          <label class="switch-row">
            <input v-model="settings.join_audit.notify_group_on_manual" type="checkbox" />
            人工审批时发送群内通知
          </label>
        </div>
        <div class="form-grid" style="margin-bottom: 14px">
          <div class="field">
            <label>审核模式</label>
            <select v-model="settings.join_audit.mode" class="select">
              <option value="hybrid">hybrid（混合风控：低分通过/高分拒/中间人工）</option>
              <option value="auto">auto（自动为主）</option>
              <option value="manual">manual（全部转人工/Web 审批）</option>
            </select>
          </div>
          <div class="field">
            <label>自动拒绝阈值（0-100）</label>
            <input
              v-model.number="settings.join_audit.risk_auto_reject_score"
              type="number"
              class="input"
            />
          </div>
          <div class="field">
            <label>转人工审核阈值（0-100）</label>
            <input
              v-model.number="settings.join_audit.risk_manual_score"
              type="number"
              class="input"
            />
          </div>
        </div>
        <div class="grid-2" style="margin-bottom: 14px">
          <div class="field">
            <label>放行暗号（每行一个）</label>
            <textarea v-model="acceptKwText" class="textarea" placeholder="NoneBot&#10;交流学习" />
          </div>
          <div class="field">
            <label>拒绝关键词（每行一个）</label>
            <textarea v-model="rejectKwText" class="textarea" placeholder="兼职&#10;刷单" />
          </div>
        </div>
        <div class="field" style="margin-bottom: 14px">
          <label>拒绝理由模板（支持 {reason}）</label>
          <input v-model="settings.join_audit.reject_reason_template" class="input" />
        </div>
        <div>
          <div class="row-gap" style="justify-content: space-between; margin-bottom: 8px">
            <strong>问答核验规则</strong>
            <button class="btn btn-secondary btn-sm" @click="addQaRule('audit')">+ 添加问答</button>
          </div>
          <div
            v-for="(rule, i) in settings.join_audit.qa_rules"
            :key="i"
            class="row-gap"
            style="margin-bottom: 8px"
          >
            <input v-model="rule.question" class="input" placeholder="问题关键词" style="flex: 1" />
            <input
              :value="rule.expected_answers.join('|')"
              class="input"
              placeholder="标准答案（| 分隔）"
              style="flex: 1"
              @input="updateQaAnswers(rule, ($event.target as HTMLInputElement).value)"
            />
            <button
              class="btn btn-danger btn-sm"
              @click="settings.join_audit.qa_rules.splice(i, 1)"
            >
              删除
            </button>
          </div>
        </div>
      </div>

      <!-- 2. Verification -->
      <div v-show="activeTab === 'verify'" class="card">
        <h3>入群后群内验证（Post-Join Verification）</h3>
        <div class="form-grid" style="margin-bottom: 14px">
          <label class="switch-row">
            <input v-model="settings.verification.enabled" type="checkbox" />
            启用入群后群内验证
          </label>
          <label class="switch-row">
            <input v-model="settings.verification.mute_before_verify" type="checkbox" />
            按钮验证期间临时禁言
          </label>
        </div>
        <div class="form-grid" style="margin-bottom: 14px">
          <div class="field">
            <label>验证方式</label>
            <select v-model="settings.verification.mode" class="select">
              <option value="math">math（算术计算题）</option>
              <option value="qa">qa（群自定义问答）</option>
              <option value="button">button（交互按钮，不支持平台自动降级为算术题）</option>
            </select>
          </div>
          <div class="field">
            <label>超时时长（秒）</label>
            <input v-model.number="settings.verification.timeout_sec" type="number" class="input" />
          </div>
          <div class="field">
            <label>最大尝试次数</label>
            <input v-model.number="settings.verification.max_attempts" type="number" class="input" />
          </div>
          <div class="field">
            <label>超时惩罚</label>
            <select v-model="settings.verification.timeout_action" class="select">
              <option value="kick">kick（移出群聊）</option>
              <option value="ban">ban（封禁拉黑）</option>
              <option value="mute">mute（禁言）</option>
            </select>
          </div>
          <div class="field">
            <label>验证提示自动撤回（秒，0 不撤回）</label>
            <input
              v-model.number="settings.verification.auto_delete_prompt_sec"
              type="number"
              class="input"
            />
          </div>
        </div>
        <div class="field" style="margin-bottom: 14px">
          <label>验证提示模板（{user_name}, {timeout}, {question}, {attempts}）</label>
          <textarea v-model="settings.verification.prompt_template" class="textarea" />
        </div>
        <div>
          <div class="row-gap" style="justify-content: space-between; margin-bottom: 8px">
            <strong>问答验证题库（mode=qa 时随机抽取）</strong>
            <button class="btn btn-secondary btn-sm" @click="addQaRule('verify')">+ 添加题目</button>
          </div>
          <div
            v-for="(rule, i) in settings.verification.qa_pool"
            :key="i"
            class="row-gap"
            style="margin-bottom: 8px"
          >
            <input v-model="rule.question" class="input" placeholder="问题" style="flex: 1" />
            <input
              :value="rule.expected_answers.join('|')"
              class="input"
              placeholder="标准答案（| 分隔）"
              style="flex: 1"
              @input="updateQaAnswers(rule, ($event.target as HTMLInputElement).value)"
            />
            <button
              class="btn btn-danger btn-sm"
              @click="settings.verification.qa_pool.splice(i, 1)"
            >
              删除
            </button>
          </div>
        </div>
      </div>

      <!-- 3. Welcome -->
      <div v-show="activeTab === 'welcome'" class="card">
        <h3>进群欢迎</h3>
        <div class="form-grid" style="margin-bottom: 14px">
          <label class="switch-row">
            <input v-model="settings.welcome.enabled" type="checkbox" />
            启用进群欢迎
          </label>
          <label class="switch-row">
            <input v-model="settings.welcome.wait_for_verify" type="checkbox" />
            验证通过后再发送欢迎语
          </label>
        </div>
        <div class="field" style="margin-bottom: 10px">
          <label>快捷插入变量</label>
          <div>
            <span class="chip" @click="insertWelcomeVar('{at}')">{at}</span>
            <span class="chip" @click="insertWelcomeVar('{user_name}')">{user_name}</span>
            <span class="chip" @click="insertWelcomeVar('{user_id}')">{user_id}</span>
            <span class="chip" @click="insertWelcomeVar('{group_name}')">{group_name}</span>
            <span class="chip" @click="insertWelcomeVar('{group_id}')">{group_id}</span>
          </div>
        </div>
        <div class="field" style="margin-bottom: 14px">
          <label>欢迎语模板</label>
          <textarea v-model="settings.welcome.template" class="textarea" />
        </div>
        <div class="form-grid" style="margin-bottom: 14px">
          <div class="field">
            <label>欢迎配图 URL（可选）</label>
            <input
              v-model="settings.welcome.image_url"
              class="input"
              placeholder="https://example.com/welcome.png"
            />
          </div>
          <div class="field">
            <label>欢迎语自动撤回（秒，0 不撤回）</label>
            <input
              v-model.number="settings.welcome.auto_delete_sec"
              type="number"
              class="input"
            />
          </div>
        </div>
        <div class="field">
          <label>实时效果预览</label>
          <div class="preview-box">{{ welcomePreview }}</div>
        </div>
      </div>

      <!-- 4. Banned Words -->
      <div v-show="activeTab === 'banword'" class="card">
        <h3>违禁词配置与词库</h3>
        <div class="form-grid" style="margin-bottom: 16px">
          <label class="switch-row">
            <input v-model="settings.banned_words.enabled" type="checkbox" />
            启用违禁词检测
          </label>
          <label class="switch-row">
            <input v-model="settings.banned_words.exempt_admins" type="checkbox" />
            豁免管理员与群主
          </label>
          <label class="switch-row">
            <input v-model="settings.banned_words.delete_message" type="checkbox" />
            命中时自动撤回消息
          </label>
          <label class="switch-row">
            <input v-model="settings.banned_words.normalize_fuzzy" type="checkbox" />
            模糊归一化（防插空格/零宽字符绕过）
          </label>
          <div class="field">
            <label>默认惩罚动作</label>
            <select v-model="settings.banned_words.default_action" class="select">
              <option value="warn">warn（警告累加升级）</option>
              <option value="delete">delete（仅撤回）</option>
              <option value="mute">mute（禁言）</option>
              <option value="kick">kick（踢出）</option>
              <option value="ban">ban（封禁拉黑）</option>
            </select>
          </div>
        </div>

        <div class="row-gap" style="margin-bottom: 12px">
          <input v-model="newBw.pattern" class="input" placeholder="输入违禁词或正则" style="flex: 1" />
          <select v-model="newBw.match_mode" class="select">
            <option value="contains">包含</option>
            <option value="fuzzy">模糊归一化</option>
            <option value="exact">精确</option>
            <option value="regex">正则</option>
          </select>
          <select v-model="newBw.action_override" class="select">
            <option value="">跟随默认</option>
            <option value="delete">仅撤回</option>
            <option value="warn">警告</option>
            <option value="mute">禁言</option>
            <option value="kick">踢出</option>
            <option value="ban">封禁</option>
          </select>
          <button class="btn btn-primary" @click="addBannedWord">添加</button>
        </div>

        <div class="field" style="margin-bottom: 14px">
          <label>批量导入（每行一个词）</label>
          <div class="row-gap">
            <textarea v-model="batchBwText" class="textarea" style="flex: 1" placeholder="违禁词1&#10;违禁词2" />
            <button class="btn btn-secondary" @click="batchImportBannedWords">批量导入</button>
          </div>
        </div>

        <div class="table-wrap">
          <table>
            <thead>
              <tr>
                <th>ID</th>
                <th>规则</th>
                <th>模式</th>
                <th>动作</th>
                <th>范围</th>
                <th>操作</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="item in bannedWords" :key="item.id">
                <td>#{{ item.id }}</td>
                <td><code>{{ item.pattern }}</code></td>
                <td><span class="badge badge-info">{{ item.match_mode }}</span></td>
                <td>{{ item.action_override || "默认" }}</td>
                <td>{{ item.group_key === "*" ? "全局" : "本群" }}</td>
                <td>
                  <button class="btn btn-danger btn-sm" @click="deleteBannedWord(item.id)">删除</button>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>

      <!-- 5. Auto Replies -->
      <div v-show="activeTab === 'reply'" class="card">
        <h3>自动回复规则</h3>
        <div class="form-grid" style="margin-bottom: 10px">
          <input v-model="newReply.name" class="input" placeholder="规则名称" />
          <input v-model="newReply.triggers" class="input" placeholder="触发词（多个用 | 分隔）" />
          <select v-model="newReply.match_mode" class="select">
            <option value="contains">包含匹配</option>
            <option value="exact">精确匹配</option>
            <option value="prefix">前缀匹配</option>
            <option value="regex">正则匹配</option>
          </select>
          <input v-model.number="newReply.cooldown_sec" type="number" class="input" placeholder="冷却秒数" />
        </div>
        <div class="row-gap" style="margin-bottom: 14px">
          <textarea
            v-model="newReply.reply_template"
            class="textarea"
            style="flex: 1"
            placeholder="回复内容（支持 {user_name}, {group_name}, 正则分组 {1}）"
          />
          <button class="btn btn-primary" @click="addAutoReply">添加规则</button>
        </div>

        <div class="table-wrap">
          <table>
            <thead>
              <tr>
                <th>ID</th>
                <th>名称</th>
                <th>触发词</th>
                <th>模式</th>
                <th>冷却</th>
                <th>状态</th>
                <th>操作</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="r in autoReplies" :key="r.id">
                <td>#{{ r.id }}</td>
                <td>{{ r.name }}</td>
                <td><code>{{ r.triggers.join(" | ") }}</code></td>
                <td><span class="badge badge-info">{{ r.match_mode }}</span></td>
                <td>{{ r.cooldown_sec }}s</td>
                <td>
                  <button
                    :class="['btn btn-sm', r.enabled ? 'btn-success' : 'btn-secondary']"
                    @click="toggleAutoReply(r)"
                  >
                    {{ r.enabled ? "启用" : "停用" }}
                  </button>
                </td>
                <td>
                  <button class="btn btn-danger btn-sm" @click="deleteAutoReply(r.id)">删除</button>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>

      <!-- 6. Anti-Spam & Punishment -->
      <div v-show="activeTab === 'antispam'" class="card">
        <h3>反垃圾策略（Anti-Spam）</h3>
        <div class="form-grid" style="margin-bottom: 14px">
          <label class="switch-row">
            <input v-model="settings.anti_spam.enabled" type="checkbox" />
            启用反垃圾检测
          </label>
          <label class="switch-row">
            <input v-model="settings.anti_spam.flood_enabled" type="checkbox" />
            高频刷屏检测
          </label>
          <label class="switch-row">
            <input v-model="settings.anti_spam.repeat_enabled" type="checkbox" />
            重复/相似刷屏检测
          </label>
          <label class="switch-row">
            <input v-model="settings.anti_spam.block_links" type="checkbox" />
            拦截未授权外链
          </label>
        </div>
        <div class="form-grid" style="margin-bottom: 14px">
          <div class="field">
            <label>刷屏时间窗（秒）</label>
            <input v-model.number="settings.anti_spam.flood_window_sec" type="number" class="input" />
          </div>
          <div class="field">
            <label>刷屏阈值（条数）</label>
            <input v-model.number="settings.anti_spam.flood_max_messages" type="number" class="input" />
          </div>
          <div class="field">
            <label>复读时间窗（秒）</label>
            <input v-model.number="settings.anti_spam.repeat_window_sec" type="number" class="input" />
          </div>
          <div class="field">
            <label>复读次数上限</label>
            <input v-model.number="settings.anti_spam.repeat_max_count" type="number" class="input" />
          </div>
          <div class="field">
            <label>新成员严格观察期（分钟）</label>
            <input
              v-model.number="settings.anti_spam.new_member_strict_minutes"
              type="number"
              class="input"
            />
          </div>
          <div class="field">
            <label>默认反垃圾动作</label>
            <select v-model="settings.anti_spam.action" class="select">
              <option value="warn">warn（警告累加）</option>
              <option value="mute">mute（直接禁言）</option>
              <option value="kick">kick（移出）</option>
              <option value="ban">ban（封禁）</option>
            </select>
          </div>
        </div>
        <div class="field" style="margin-bottom: 18px">
          <label>外链域名白名单（每行一个，例如 github.com）</label>
          <textarea v-model="linkWhitelistText" class="textarea" />
        </div>

        <hr style="border: none; border-top: 1px solid var(--border); margin: 18px 0" />

        <h3>惩罚与阶梯升级（Punishment Escalation）</h3>
        <div class="form-grid" style="margin-bottom: 14px">
          <div class="field">
            <label>警告有效衰减周期（小时）</label>
            <input v-model.number="settings.punishment.warn_ttl_hours" type="number" class="input" />
          </div>
          <div class="field">
            <label>默认升级警告次数</label>
            <input v-model.number="settings.punishment.warn_threshold" type="number" class="input" />
          </div>
          <div class="field">
            <label>默认升级动作</label>
            <select v-model="settings.punishment.warn_escalation_action" class="select">
              <option value="mute">mute（禁言）</option>
              <option value="kick">kick（踢出）</option>
              <option value="ban">ban（封禁）</option>
            </select>
          </div>
          <div class="field">
            <label>升级禁言时长（秒）</label>
            <input
              v-model.number="settings.punishment.warn_escalation_mute_sec"
              type="number"
              class="input"
            />
          </div>
        </div>

        <div class="row-gap" style="justify-content: space-between; margin-bottom: 8px">
          <strong>自定义多级阶梯（留空则使用上方默认阈值）</strong>
          <button class="btn btn-secondary btn-sm" @click="addEscalationStep">+ 添加阶梯</button>
        </div>
        <div
          v-for="(step, i) in settings.punishment.escalation_steps"
          :key="i"
          class="row-gap"
          style="margin-bottom: 8px"
        >
          <span>警告满</span>
          <input v-model.number="step.count" type="number" class="input" style="width: 80px" />
          <span>次 →</span>
          <select v-model="step.action" class="select">
            <option value="mute">禁言</option>
            <option value="kick">踢出</option>
            <option value="ban">封禁</option>
          </select>
          <input
            v-model.number="step.duration_sec"
            type="number"
            class="input"
            style="width: 120px"
            placeholder="禁言秒数"
          />
          <button
            class="btn btn-danger btn-sm"
            @click="settings.punishment.escalation_steps.splice(i, 1)"
          >
            删除
          </button>
        </div>
      </div>

      <!-- 7. AI Smart Moderation -->
      <div v-show="activeTab === 'ai'" class="card">
        <h3>AI 智能审核与群管（OpenAI ChatCompletion）</h3>
        <div class="form-grid" style="margin-bottom: 14px">
          <label class="switch-row">
            <input v-model="settings.ai.enabled" type="checkbox" />
            启用本群 AI 智能审核
          </label>
          <label class="switch-row">
            <input v-model="settings.ai.join_audit_enabled" type="checkbox" />
            启用入群申请 AI 审核
          </label>
          <label class="switch-row">
            <input v-model="settings.ai.message_audit_enabled" type="checkbox" />
            启用群消息 AI 违规审核
          </label>
          <label class="switch-row">
            <input v-model="settings.ai.exempt_admins" type="checkbox" />
            豁免管理员与群主消息
          </label>
          <label class="switch-row">
            <input v-model="settings.ai.delete_violation_message" type="checkbox" />
            消息违规时自动撤回
          </label>
        </div>

        <div class="form-grid">
          <div class="field">
            <label>绑定 AI 提供商</label>
            <select v-model="settings.ai.provider_id" class="select">
              <option :value="null">跟随全局默认提供商</option>
              <option v-for="p in aiProviders" :key="p.id" :value="p.id">
                {{ p.name }}（{{ p.model }}）
              </option>
            </select>
          </div>
          <div class="field">
            <label>消息违规判定阈值（1..100）</label>
            <input
              v-model.number="settings.ai.message_violation_threshold"
              type="number"
              class="input"
            />
          </div>
          <div class="field">
            <label>AI 默认惩罚动作</label>
            <select v-model="settings.ai.message_default_action" class="select">
              <option value="none">仅记录</option>
              <option value="delete">仅撤回</option>
              <option value="warn">警告</option>
              <option value="mute">禁言</option>
              <option value="kick">踢出</option>
              <option value="ban">封禁</option>
            </select>
          </div>
          <div class="field">
            <label>AI 自动执行最高惩罚上限</label>
            <select v-model="settings.ai.max_auto_action" class="select">
              <option value="delete">仅撤回</option>
              <option value="warn">警告</option>
              <option value="mute">禁言</option>
              <option value="kick">踢出</option>
              <option value="ban">封禁</option>
            </select>
          </div>
          <div class="field">
            <label>触发审核最短消息长度</label>
            <input v-model.number="settings.ai.min_message_length" type="number" class="input" />
          </div>
          <div class="field">
            <label>禁言时长（秒）</label>
            <input v-model.number="settings.ai.mute_duration_sec" type="number" class="input" />
          </div>
        </div>

        <div class="field" style="margin-top: 12px">
          <label>群自定义审核补充规则（最多 1000 字，受安全边界隔离保护）</label>
          <textarea
            v-model="settings.ai.custom_rules"
            class="textarea"
            rows="4"
            maxlength="1000"
            placeholder="例如：禁止讨论外挂、代考、站外引流广告；正常技术交流放行。"
          />
        </div>
      </div>
    </template>

    <div v-if="toast" :class="['toast', { error: toast.error }]">
      {{ toast.msg }}
    </div>
  </div>
</template>
