<script setup lang="ts">
import { onMounted, ref } from "vue";
import { api } from "../api/client";
import type {
  AuditLogItem,
  BlacklistItem,
  GroupItem,
  WarningItem,
} from "../types";

const tab = ref<"logs" | "warnings" | "blacklist">("logs");

// Logs
const logs = ref<AuditLogItem[]>([]);
const logsTotal = ref(0);
const logsPage = ref(1);
const moduleFilter = ref("");
const userFilter = ref("");

// Warnings
const warnings = ref<WarningItem[]>([]);
const warningsTotal = ref(0);
const warningsPage = ref(1);
const activeOnly = ref(true);

// Blacklist
const groups = ref<GroupItem[]>([]);
const blGroupKey = ref("");
const blacklist = ref<BlacklistItem[]>([]);
const newBlUser = ref("");
const newBlReason = ref("");

const toast = ref<string | null>(null);
function showToast(msg: string) {
  toast.value = msg;
  setTimeout(() => (toast.value = null), 2600);
}

async function loadLogs() {
  const res = await api.listAuditLogs({
    module: moduleFilter.value || undefined,
    user_id: userFilter.value.trim() || undefined,
    page: logsPage.value,
    page_size: 20,
  });
  logs.value = res.items;
  logsTotal.value = res.total;
}

async function loadWarnings() {
  const res = await api.listWarnings({
    active_only: activeOnly.value,
    page: warningsPage.value,
  });
  warnings.value = res.items;
  warningsTotal.value = res.total;
}

async function revoke(id: number) {
  await api.revokeWarning(id);
  showToast(`已撤销警告 #${id}`);
  await loadWarnings();
}

async function loadBlacklist() {
  if (!blGroupKey.value) return;
  const res = await api.listBlacklist(blGroupKey.value);
  blacklist.value = res.items;
}

async function addBl() {
  if (!blGroupKey.value || !newBlUser.value.trim()) return;
  await api.addBlacklist(blGroupKey.value, newBlUser.value.trim(), newBlReason.value.trim());
  newBlUser.value = "";
  newBlReason.value = "";
  showToast("已加入黑名单");
  await loadBlacklist();
}

async function removeBl(userId: string) {
  await api.removeBlacklist(blGroupKey.value, userId);
  showToast("已移出黑名单");
  await loadBlacklist();
}

onMounted(async () => {
  await Promise.all([loadLogs(), loadWarnings()]);
  const g = await api.listGroups();
  groups.value = g.items;
  if (groups.value.length > 0) {
    blGroupKey.value = groups.value[0].group_key;
    await loadBlacklist();
  }
});
</script>

<template>
  <div>
    <div class="page-header">
      <div>
        <h1 class="page-title">警告、黑名单与审计日志</h1>
        <p class="page-subtitle">完整追溯每次风控拦截、入群审批、惩罚升级与配置变更</p>
      </div>
    </div>

    <div class="tabs">
      <button :class="['tab', { active: tab === 'logs' }]" @click="tab = 'logs'">审计日志</button>
      <button :class="['tab', { active: tab === 'warnings' }]" @click="tab = 'warnings'">警告记录</button>
      <button :class="['tab', { active: tab === 'blacklist' }]" @click="tab = 'blacklist'">黑名单</button>
    </div>

    <!-- Logs -->
    <div v-show="tab === 'logs'" class="card">
      <div class="row-gap" style="margin-bottom: 12px">
        <select v-model="moduleFilter" class="select" @change="logsPage = 1; loadLogs()">
          <option value="">全部模块</option>
          <option value="join_audit">join_audit</option>
          <option value="verification">verification</option>
          <option value="welcome">welcome</option>
          <option value="banned_word">banned_word</option>
          <option value="anti_spam">anti_spam</option>
          <option value="auto_reply">auto_reply</option>
          <option value="punishment">punishment</option>
          <option value="config">config</option>
        </select>
        <input
          v-model="userFilter"
          class="input"
          placeholder="按用户 ID 筛选"
          @keyup.enter="logsPage = 1; loadLogs()"
        />
        <button class="btn btn-secondary" @click="logsPage = 1; loadLogs()">筛选</button>
      </div>
      <div class="table-wrap">
        <table>
          <thead>
            <tr>
              <th>时间</th>
              <th>群组</th>
              <th>模块</th>
              <th>动作</th>
              <th>目标用户</th>
              <th>操作者</th>
              <th>状态</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="l in logs" :key="l.id">
              <td>{{ l.created_at?.slice(0, 19).replace("T", " ") }}</td>
              <td><code>{{ l.group_key }}</code></td>
              <td><span class="badge badge-info">{{ l.module }}</span></td>
              <td>
                {{ l.action }}
                <div v-if="l.error_message" style="color: #fca5a5; font-size: 12px">
                  {{ l.error_message }}
                </div>
              </td>
              <td><code>{{ l.user_id || "-" }}</code></td>
              <td><code>{{ l.operator_id || "-" }}</code></td>
              <td>
                <span :class="['badge', l.success ? 'badge-ok' : 'badge-danger']">
                  {{ l.success ? "成功" : "失败" }}
                </span>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
      <div class="pagination">
        <span>共 {{ logsTotal }} 条</span>
        <button class="btn btn-secondary btn-sm" :disabled="logsPage <= 1" @click="logsPage--; loadLogs()">
          上一页
        </button>
        <span>第 {{ logsPage }} 页</span>
        <button
          class="btn btn-secondary btn-sm"
          :disabled="logsPage * 20 >= logsTotal"
          @click="logsPage++; loadLogs()"
        >
          下一页
        </button>
      </div>
    </div>

    <!-- Warnings -->
    <div v-show="tab === 'warnings'" class="card">
      <div class="row-gap" style="margin-bottom: 12px">
        <label class="switch-row">
          <input v-model="activeOnly" type="checkbox" @change="warningsPage = 1; loadWarnings()" />
          仅显示未过期且未撤销的有效警告
        </label>
        <button class="btn btn-secondary btn-sm" @click="loadWarnings">刷新</button>
      </div>
      <div class="table-wrap">
        <table>
          <thead>
            <tr>
              <th>ID</th>
              <th>群组</th>
              <th>用户</th>
              <th>来源</th>
              <th>原因</th>
              <th>过期时间</th>
              <th>操作</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="w in warnings" :key="w.id">
              <td>#{{ w.id }}</td>
              <td><code>{{ w.group_key }}</code></td>
              <td><code>{{ w.user_id }}</code></td>
              <td><span class="badge badge-warn">{{ w.source }}</span></td>
              <td>{{ w.reason }}</td>
              <td>{{ w.expires_at?.slice(0, 19).replace("T", " ") }}</td>
              <td>
                <span v-if="w.revoked" class="badge badge-muted">已撤销</span>
                <button v-else class="btn btn-secondary btn-sm" @click="revoke(w.id)">撤销</button>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>

    <!-- Blacklist -->
    <div v-show="tab === 'blacklist'" class="card">
      <div class="row-gap" style="margin-bottom: 14px">
        <select v-model="blGroupKey" class="select" @change="loadBlacklist">
          <option v-for="g in groups" :key="g.group_key" :value="g.group_key">
            {{ g.group_name || g.group_id }} ({{ g.adapter }})
          </option>
        </select>
        <input v-model="newBlUser" class="input" placeholder="用户 ID" />
        <input v-model="newBlReason" class="input" placeholder="拉黑理由" style="flex: 1" />
        <button class="btn btn-danger" @click="addBl">加入黑名单</button>
      </div>
      <div class="table-wrap">
        <table>
          <thead>
            <tr>
              <th>用户 ID</th>
              <th>理由</th>
              <th>操作者</th>
              <th>时间</th>
              <th>操作</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="b in blacklist" :key="b.id">
              <td><code>{{ b.user_id }}</code></td>
              <td>{{ b.reason || "-" }}</td>
              <td><code>{{ b.operator_id }}</code></td>
              <td>{{ b.created_at?.slice(0, 19).replace("T", " ") }}</td>
              <td>
                <button class="btn btn-secondary btn-sm" @click="removeBl(b.user_id)">移出</button>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>

    <div v-if="toast" class="toast">{{ toast }}</div>
  </div>
</template>
