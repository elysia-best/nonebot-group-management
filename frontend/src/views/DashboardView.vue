<script setup lang="ts">
import { onMounted, ref } from "vue";
import { api } from "../api/client";
import type {
  AdapterCapabilities,
  AuditLogItem,
  BotInfo,
  OverviewStats,
} from "../types";

const loading = ref(true);
const stats = ref<OverviewStats | null>(null);
const bots = ref<BotInfo[]>([]);
const adapters = ref<AdapterCapabilities[]>([]);
const recentLogs = ref<AuditLogItem[]>([]);
const error = ref("");

async function load() {
  loading.value = true;
  error.value = "";
  try {
    const data = await api.overview();
    stats.value = data.stats;
    bots.value = data.bots;
    adapters.value = data.adapters;
    recentLogs.value = data.recent_logs;
  } catch (e) {
    error.value = e instanceof Error ? e.message : "加载失败";
  } finally {
    loading.value = false;
  }
}

onMounted(load);

const capLabels: { key: keyof AdapterCapabilities; label: string }[] = [
  { key: "approve_join_request", label: "入群审批" },
  { key: "list_join_requests", label: "拉取申请列表" },
  { key: "mute", label: "禁言" },
  { key: "kick", label: "踢人" },
  { key: "ban", label: "封禁拉黑" },
  { key: "delete_message", label: "消息撤回" },
  { key: "button_interaction", label: "按钮验证" },
  { key: "passive_reply_only", label: "被动回复限制" },
];
</script>

<template>
  <div>
    <div class="page-header">
      <div>
        <h1 class="page-title">总览看板</h1>
        <p class="page-subtitle">实时查看在线 Bot、适配器执行能力与近 24 小时审核动态</p>
      </div>
      <div class="row-gap">
        <button class="btn btn-secondary" @click="load">刷新</button>
        <router-link class="btn btn-primary" to="/join-requests">
          处理入群审批
        </router-link>
      </div>
    </div>

    <p v-if="error" class="card" style="color: #fca5a5">{{ error }}</p>

    <div v-if="stats" class="grid-4">
      <div class="kpi">
        <div class="kpi-label">已纳管群组</div>
        <div class="kpi-value">{{ stats.group_count }}</div>
      </div>
      <div class="kpi">
        <div class="kpi-label">待审批入群申请</div>
        <div class="kpi-value" style="color: #fcd34d">
          {{ stats.pending_join_requests }}
        </div>
      </div>
      <div class="kpi">
        <div class="kpi-label">进行中群内验证</div>
        <div class="kpi-value" style="color: #a5b4fc">
          {{ stats.pending_verifications }}
        </div>
      </div>
      <div class="kpi">
        <div class="kpi-label">近 24h 处置/事件</div>
        <div class="kpi-value" style="color: #6ee7b7">
          {{ stats.events_24h.total }}
        </div>
      </div>
    </div>

    <div class="grid-2">
      <div class="card">
        <h3>在线机器人实例</h3>
        <div v-if="!bots.length" class="page-subtitle">
          当前暂无在线 Bot 连接（可在机器人启动后刷新查看）。
        </div>
        <div v-else class="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Bot ID</th>
                <th>适配器</th>
                <th>能力摘要</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="b in bots" :key="b.self_id">
                <td><code>{{ b.self_id }}</code></td>
                <td><span class="badge badge-info">{{ b.adapter }}</span></td>
                <td>
                  <span v-if="b.capabilities.approve_join_request" class="badge badge-ok">审批</span>
                  <span v-if="b.capabilities.mute" class="badge badge-ok">禁言</span>
                  <span v-if="b.capabilities.kick" class="badge badge-ok">踢人</span>
                  <span v-if="b.capabilities.delete_message" class="badge badge-ok">撤回</span>
                  <span v-if="b.capabilities.button_interaction" class="badge badge-info">按钮</span>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>

      <div class="card">
        <h3>24h 模块统计</h3>
        <div v-if="stats" class="form-grid" style="grid-template-columns: repeat(3, 1fr)">
          <div>
            <div class="kpi-label">入群预审</div>
            <div style="font-size: 20px; font-weight: 700">{{ stats.events_24h.join_audit }}</div>
          </div>
          <div>
            <div class="kpi-label">进群验证</div>
            <div style="font-size: 20px; font-weight: 700">{{ stats.events_24h.verification }}</div>
          </div>
          <div>
            <div class="kpi-label">违禁词拦截</div>
            <div style="font-size: 20px; font-weight: 700">{{ stats.events_24h.banned_word }}</div>
          </div>
          <div>
            <div class="kpi-label">反垃圾拦截</div>
            <div style="font-size: 20px; font-weight: 700">{{ stats.events_24h.anti_spam }}</div>
          </div>
          <div>
            <div class="kpi-label">自动回复</div>
            <div style="font-size: 20px; font-weight: 700">{{ stats.events_24h.auto_reply }}</div>
          </div>
          <div>
            <div class="kpi-label">规则总数</div>
            <div style="font-size: 20px; font-weight: 700">
              {{ stats.active_banned_words + stats.active_auto_replies }}
            </div>
          </div>
        </div>
      </div>
    </div>

    <div class="card">
      <h3>适配器执行层能力矩阵</h3>
      <div class="table-wrap">
        <table>
          <thead>
            <tr>
              <th>适配器</th>
              <th v-for="c in capLabels" :key="c.key">{{ c.label }}</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="a in adapters" :key="a.adapter_name">
              <td><strong>{{ a.adapter_name }}</strong></td>
              <td v-for="c in capLabels" :key="c.key">
                <span :class="['badge', a[c.key] ? 'badge-ok' : 'badge-muted']">
                  {{ a[c.key] ? "支持" : "无/降级" }}
                </span>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>

    <div class="card">
      <div class="row-gap" style="justify-content: space-between; margin-bottom: 10px">
        <h3 style="margin: 0">最近审计事件</h3>
        <router-link class="btn btn-secondary btn-sm" to="/moderation">查看全部</router-link>
      </div>
      <div v-if="!recentLogs.length" class="page-subtitle">暂无审计日志。</div>
      <div v-else class="table-wrap">
        <table>
          <thead>
            <tr>
              <th>时间</th>
              <th>群组</th>
              <th>模块</th>
              <th>动作</th>
              <th>用户</th>
              <th>状态</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="log in recentLogs" :key="log.id">
              <td>{{ log.created_at?.slice(0, 19).replace("T", " ") }}</td>
              <td><code>{{ log.group_key }}</code></td>
              <td><span class="badge badge-info">{{ log.module }}</span></td>
              <td>{{ log.action }}</td>
              <td><code>{{ log.user_id || "-" }}</code></td>
              <td>
                <span :class="['badge', log.success ? 'badge-ok' : 'badge-danger']">
                  {{ log.success ? "成功" : "失败" }}
                </span>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>
  </div>
</template>
