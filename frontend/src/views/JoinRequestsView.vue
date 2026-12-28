<script setup lang="ts">
import { onMounted, ref } from "vue";
import { api } from "../api/client";
import type { JoinRequestItem } from "../types";

const items = ref<JoinRequestItem[]>([]);
const total = ref(0);
const page = ref(1);
const statusFilter = ref("pending");
const toast = ref<{ msg: string; error?: boolean } | null>(null);

function showToast(msg: string, error = false) {
  toast.value = { msg, error };
  setTimeout(() => (toast.value = null), 3000);
}

async function load() {
  try {
    const res = await api.listJoinRequests({
      status: statusFilter.value || undefined,
      page: page.value,
      page_size: 20,
    });
    items.value = res.items;
    total.value = res.total;
  } catch (e) {
    showToast(e instanceof Error ? e.message : "加载失败", true);
  }
}

async function approve(id: number) {
  try {
    const res = await api.approveJoinRequest(id);
    showToast(res.ok ? `已通过申请 #${id}` : `状态已更新（${res.detail}）`, !res.ok);
    await load();
  } catch (e) {
    showToast(e instanceof Error ? e.message : "审批失败", true);
  }
}

async function reject(id: number, addBlacklist: boolean) {
  const reason = window.prompt(
    addBlacklist ? "请输入拒绝并拉黑的理由：" : "请输入拒绝理由（可留空）：",
    ""
  );
  if (reason === null) return;
  try {
    const res = await api.rejectJoinRequest(id, {
      reason: reason || undefined,
      add_blacklist: addBlacklist,
    });
    showToast(
      res.ok ? `已拒绝申请 #${id}` : `状态已更新（${res.detail}）`,
      !res.ok
    );
    await load();
  } catch (e) {
    showToast(e instanceof Error ? e.message : "操作失败", true);
  }
}

function riskBadgeClass(score: number) {
  if (score >= 80) return "badge-danger";
  if (score >= 40) return "badge-warn";
  return "badge-ok";
}

onMounted(load);
</script>

<template>
  <div>
    <div class="page-header">
      <div>
        <h1 class="page-title">入群审批队列</h1>
        <p class="page-subtitle">集中处理 OneBot V11 与 QQ 官方 Bot 的加群申请，联动风控评分与官方风险提示</p>
      </div>
      <div class="row-gap">
        <select v-model="statusFilter" class="select" @change="page = 1; load()">
          <option value="pending">待审批</option>
          <option value="approved">已通过</option>
          <option value="rejected">已拒绝</option>
          <option value="auto_approved">平台自动通过</option>
          <option value="">全部</option>
        </select>
        <button class="btn btn-secondary" @click="load">刷新</button>
      </div>
    </div>

    <div class="card">
      <div v-if="!items.length" class="page-subtitle">暂无符合条件的入群申请记录。</div>
      <div v-else class="table-wrap">
        <table>
          <thead>
            <tr>
              <th>ID</th>
              <th>群组 / 平台</th>
              <th>申请人</th>
              <th>附言 / 问答</th>
              <th>风控评分与原因</th>
              <th>状态</th>
              <th>操作</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="r in items" :key="r.id">
              <td>#{{ r.id }}</td>
              <td>
                <div><code>{{ r.group_id }}</code></div>
                <span class="badge badge-info">{{ r.adapter }}</span>
              </td>
              <td>
                <div><strong>{{ r.username || r.user_id }}</strong></div>
                <div class="page-subtitle"><code>{{ r.user_id }}</code></div>
                <div v-if="r.verify_info.user_level !== undefined && r.verify_info.user_level !== null" class="row-gap" style="margin-top: 4px">
                  <span class="badge badge-info">Lv.{{ r.verify_info.user_level }}</span>
                  <span v-if="r.verify_info.is_new_account" class="badge badge-warn">新号</span>
                </div>
                <div v-if="r.verify_info.user_bio" class="page-subtitle" style="margin-top: 4px; max-width: 220px">
                  签名：{{ r.verify_info.user_bio }}
                </div>
              </td>
              <td style="max-width: 280px">
                <div>{{ r.comment || "（无附言）" }}</div>
                <div
                  v-for="(qa, idx) in r.verify_info.qa_pairs || []"
                  :key="idx"
                  class="page-subtitle"
                >
                  Q: {{ qa.question }} / A: {{ qa.answer }}
                </div>
                <div v-if="r.verify_info.risk_tips" style="color: #fcd34d; font-size: 12px">
                  官方提示：{{ r.verify_info.risk_tips }}
                </div>
              </td>
              <td>
                <span :class="['badge', riskBadgeClass(r.risk_score)]">
                  风险 {{ r.risk_score }}
                </span>
                <div v-for="(reason, i) in r.risk_reasons" :key="i" class="page-subtitle">
                  · {{ reason }}
                </div>
                <div v-if="r.verify_info.ai_audit" class="page-subtitle" style="margin-top: 4px">
                  <span class="badge badge-info">
                    AI: {{ r.verify_info.ai_audit.decision }} ({{ r.verify_info.ai_audit.risk_score }})
                  </span>
                  <span v-if="r.verify_info.ai_audit.reason"> {{ r.verify_info.ai_audit.reason }}</span>
                </div>
              </td>
              <td>
                <span
                  :class="[
                    'badge',
                    r.status === 'pending'
                      ? 'badge-warn'
                      : r.status === 'rejected'
                      ? 'badge-danger'
                      : 'badge-ok',
                  ]"
                >
                  {{ r.status }}
                </span>
              </td>
              <td>
                <div v-if="r.status === 'pending'" class="row-gap">
                  <button class="btn btn-success btn-sm" @click="approve(r.id)">通过</button>
                  <button class="btn btn-secondary btn-sm" @click="reject(r.id, false)">拒绝</button>
                  <button class="btn btn-danger btn-sm" @click="reject(r.id, true)">拉黑</button>
                </div>
                <span v-else class="page-subtitle">
                  {{ r.decided_by || "-" }}
                </span>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
      <div class="pagination">
        <span>共 {{ total }} 条</span>
        <button class="btn btn-secondary btn-sm" :disabled="page <= 1" @click="page--; load()">
          上一页
        </button>
        <span>第 {{ page }} 页</span>
        <button
          class="btn btn-secondary btn-sm"
          :disabled="page * 20 >= total"
          @click="page++; load()"
        >
          下一页
        </button>
      </div>
    </div>

    <div v-if="toast" :class="['toast', { error: toast.error }]">
      {{ toast.msg }}
    </div>
  </div>
</template>
