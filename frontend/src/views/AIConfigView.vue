<script setup lang="ts">
import { onMounted, ref } from "vue";
import { api } from "../api/client";
import type {
  AIPromptsPreview,
  AIProviderItem,
  AIProviderTestResult,
} from "../types";

interface ProviderPreset {
  label: string;
  name: string;
  base_url: string;
  model: string;
}

const PRESETS: ProviderPreset[] = [
  {
    label: "OpenAI",
    name: "OpenAI",
    base_url: "https://api.openai.com/v1",
    model: "gpt-4o-mini",
  },
  {
    label: "DeepSeek",
    name: "DeepSeek",
    base_url: "https://api.deepseek.com/v1",
    model: "deepseek-chat",
  },
  {
    label: "通义千问",
    name: "通义千问",
    base_url: "https://dashscope.aliyuncs.com/compatible-mode/v1",
    model: "qwen-plus",
  },
  {
    label: "智谱 GLM",
    name: "智谱 GLM",
    base_url: "https://open.bigmodel.cn/api/paas/v4",
    model: "glm-4-flash",
  },
  {
    label: "Ollama",
    name: "本地 Ollama",
    base_url: "http://127.0.0.1:11434/v1",
    model: "qwen2.5:7b",
  },
  {
    label: "自定义",
    name: "",
    base_url: "https://",
    model: "",
  },
];

const providers = ref<AIProviderItem[]>([]);
const prompts = ref<AIPromptsPreview | null>(null);
const editingId = ref<number | null>(null);
const testingId = ref<number | null>(null);
const testResults = ref<Record<number, AIProviderTestResult>>({});
const toast = ref<{ msg: string; error?: boolean } | null>(null);

const form = ref({
  name: "OpenAI",
  base_url: "https://api.openai.com/v1",
  api_key: "",
  model: "gpt-4o-mini",
  timeout_sec: 15,
  temperature: 0.1,
  max_tokens: 512,
  enabled: true,
  is_default: true,
});

function showToast(msg: string, error = false) {
  toast.value = { msg, error };
  setTimeout(() => (toast.value = null), 3000);
}

function applyPreset(p: ProviderPreset) {
  form.value.name = p.name;
  form.value.base_url = p.base_url;
  form.value.model = p.model;
}

function resetForm() {
  editingId.value = null;
  form.value = {
    name: "OpenAI",
    base_url: "https://api.openai.com/v1",
    api_key: "",
    model: "gpt-4o-mini",
    timeout_sec: 15,
    temperature: 0.1,
    max_tokens: 512,
    enabled: true,
    is_default: providers.value.length === 0,
  };
}

function startEdit(item: AIProviderItem) {
  editingId.value = item.id;
  form.value = {
    name: item.name,
    base_url: item.base_url,
    api_key: "",
    model: item.model,
    timeout_sec: item.timeout_sec,
    temperature: item.temperature,
    max_tokens: item.max_tokens,
    enabled: item.enabled,
    is_default: item.is_default,
  };
}

async function loadAll() {
  try {
    const [provRes, promptRes] = await Promise.all([
      api.listAIProviders(),
      api.getAIPrompts(),
    ]);
    providers.value = provRes.items;
    prompts.value = promptRes;
  } catch (e) {
    showToast(e instanceof Error ? e.message : "加载 AI 配置失败", true);
  }
}

async function saveProvider() {
  try {
    if (editingId.value === null) {
      await api.createAIProvider(form.value);
      showToast("已新增 AI 提供商");
    } else {
      const payload: Record<string, unknown> = {
        name: form.value.name,
        base_url: form.value.base_url,
        model: form.value.model,
        timeout_sec: form.value.timeout_sec,
        temperature: form.value.temperature,
        max_tokens: form.value.max_tokens,
        enabled: form.value.enabled,
        is_default: form.value.is_default,
      };
      if (form.value.api_key.trim()) {
        payload.api_key = form.value.api_key.trim();
      }
      await api.updateAIProvider(editingId.value, payload);
      showToast("已更新 AI 提供商");
    }
    resetForm();
    await loadAll();
  } catch (e) {
    showToast(e instanceof Error ? e.message : "保存失败", true);
  }
}

async function setDefault(item: AIProviderItem) {
  try {
    await api.updateAIProvider(item.id, { is_default: true });
    showToast(`已将 ${item.name} 设为全局默认`);
    await loadAll();
  } catch (e) {
    showToast(e instanceof Error ? e.message : "切换默认失败", true);
  }
}

async function removeProvider(item: AIProviderItem) {
  if (!window.confirm(`确定删除提供商「${item.name}」吗？`)) return;
  try {
    await api.deleteAIProvider(item.id);
    showToast("已删除提供商");
    if (editingId.value === item.id) resetForm();
    await loadAll();
  } catch (e) {
    showToast(e instanceof Error ? e.message : "删除失败", true);
  }
}

async function testProvider(item: AIProviderItem) {
  testingId.value = item.id;
  try {
    const res = await api.testAIProvider(item.id);
    testResults.value[item.id] = res;
    if (res.ok) {
      showToast(`连接成功（${res.latency_ms}ms）：${res.reply || "OK"}`);
    } else {
      showToast(`连接失败（${res.latency_ms}ms）：${res.error || "未知错误"}`, true);
    }
  } catch (e) {
    showToast(e instanceof Error ? e.message : "测试请求失败", true);
  } finally {
    testingId.value = null;
  }
}

onMounted(loadAll);
</script>

<template>
  <div>
    <div class="page-header">
      <div>
        <h1 class="page-title">AI 提供商与安全提示词配置</h1>
        <p class="page-subtitle">
          支持 OpenAI 及所有兼容 ChatCompletion 协议的服务商（DeepSeek / 通义千问 / 智谱 / 本地 Ollama）
        </p>
      </div>
      <button class="btn btn-secondary" @click="loadAll">刷新</button>
    </div>

    <div class="card" style="margin-bottom: 16px">
      <h3>{{ editingId === null ? "新增 AI 提供商" : `编辑 AI 提供商 #${editingId}` }}</h3>
      <div class="row-gap" style="margin-bottom: 12px; flex-wrap: wrap">
        <span class="page-subtitle">快速填充预设：</span>
        <button
          v-for="p in PRESETS"
          :key="p.label"
          class="btn btn-secondary btn-sm"
          type="button"
          @click="applyPreset(p)"
        >
          {{ p.label }}
        </button>
      </div>

      <div class="form-grid">
        <div class="field">
          <label>提供商名称</label>
          <input v-model="form.name" class="input" placeholder="例如 DeepSeek" />
        </div>
        <div class="field">
          <label>API Base URL</label>
          <input
            v-model="form.base_url"
            class="input"
            placeholder="https://api.openai.com/v1"
          />
        </div>
        <div class="field">
          <label>
            API Key
            <span v-if="editingId !== null" class="page-subtitle">（留空则保持原密钥不变）</span>
          </label>
          <input
            v-model="form.api_key"
            type="password"
            class="input"
            placeholder="sk-..."
          />
        </div>
        <div class="field">
          <label>ChatCompletion 模型</label>
          <input v-model="form.model" class="input" placeholder="gpt-4o-mini" />
        </div>
        <div class="field">
          <label>超时秒数（3..120）</label>
          <input v-model.number="form.timeout_sec" type="number" class="input" />
        </div>
        <div class="field">
          <label>采样温度（0.0..2.0）</label>
          <input v-model.number="form.temperature" type="number" step="0.1" class="input" />
        </div>
        <div class="field">
          <label>最大输出 Token（64..4096）</label>
          <input v-model.number="form.max_tokens" type="number" class="input" />
        </div>
        <div class="field" style="justify-content: flex-end">
          <label class="switch-row">
            <input v-model="form.enabled" type="checkbox" />
            启用该提供商
          </label>
          <label class="switch-row">
            <input v-model="form.is_default" type="checkbox" />
            设为全局默认提供商
          </label>
        </div>
      </div>

      <div class="row-gap" style="margin-top: 12px">
        <button class="btn btn-primary" @click="saveProvider">
          {{ editingId === null ? "保存并添加" : "保存修改" }}
        </button>
        <button v-if="editingId !== null" class="btn btn-secondary" @click="resetForm">
          取消编辑
        </button>
      </div>
    </div>

    <div class="card" style="margin-bottom: 16px">
      <h3>已配置提供商列表</h3>
      <div v-if="!providers.length" class="page-subtitle">暂无 AI 提供商，请先在上方添加。</div>
      <div v-else class="table-wrap">
        <table>
          <thead>
            <tr>
              <th>名称</th>
              <th>模型 &amp; 接口地址</th>
              <th>密钥状态</th>
              <th>状态</th>
              <th>连通性测试</th>
              <th>操作</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="item in providers" :key="item.id">
              <td>
                <strong>{{ item.name }}</strong>
                <span v-if="item.is_default" class="badge badge-ok" style="margin-left: 6px">
                  默认
                </span>
              </td>
              <td>
                <div><code>{{ item.model }}</code></div>
                <div class="page-subtitle">{{ item.base_url }}</div>
              </td>
              <td>
                <code>{{ item.has_api_key ? item.api_key_masked : "未填写（本地免密）" }}</code>
              </td>
              <td>
                <span :class="['badge', item.enabled ? 'badge-ok' : 'badge-warn']">
                  {{ item.enabled ? "已启用" : "已禁用" }}
                </span>
              </td>
              <td>
                <button
                  class="btn btn-secondary btn-sm"
                  :disabled="testingId === item.id"
                  @click="testProvider(item)"
                >
                  {{ testingId === item.id ? "测试中..." : "测试连接" }}
                </button>
                <div v-if="testResults[item.id]" class="page-subtitle" style="margin-top: 4px">
                  <span v-if="testResults[item.id].ok" style="color: #34d399">
                    ✓ {{ testResults[item.id].latency_ms }}ms
                  </span>
                  <span v-else style="color: #f87171">
                    ✗ {{ testResults[item.id].error }}
                  </span>
                </div>
              </td>
              <td>
                <div class="row-gap">
                  <button
                    v-if="!item.is_default"
                    class="btn btn-secondary btn-sm"
                    @click="setDefault(item)"
                  >
                    设为默认
                  </button>
                  <button class="btn btn-secondary btn-sm" @click="startEdit(item)">编辑</button>
                  <button class="btn btn-danger btn-sm" @click="removeProvider(item)">删除</button>
                </div>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>

    <div v-if="prompts" class="card">
      <h3>内置防提示词注入系统提示词（只读预览）</h3>
      <p class="page-subtitle" style="margin-bottom: 12px">
        系统内置随机边界隔离、不可信数据声明与服务端输出兜底校验，群自定义规则无法覆盖以下安全底线。
      </p>
      <div class="form-grid">
        <div class="field">
          <label>入群审核系统提示词</label>
          <textarea
            class="textarea"
            rows="10"
            readonly
            :value="prompts.join_audit_system_prompt"
          />
        </div>
        <div class="field">
          <label>群消息审核系统提示词</label>
          <textarea
            class="textarea"
            rows="10"
            readonly
            :value="prompts.message_audit_system_prompt"
          />
        </div>
      </div>
    </div>

    <div v-if="toast" :class="['toast', { error: toast.error }]">
      {{ toast.msg }}
    </div>
  </div>
</template>
