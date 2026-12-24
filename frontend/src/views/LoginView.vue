<script setup lang="ts">
import { ref } from "vue";
import { useRouter } from "vue-router";
import { api, setToken } from "../api/client";

const router = useRouter();
const username = ref("admin");
const password = ref("");
const error = ref("");
const loading = ref(false);

async function submit() {
  error.value = "";
  loading.value = true;
  try {
    const res = await api.login(username.value.trim(), password.value);
    setToken(res.access_token);
    router.push({ name: "dashboard" });
  } catch (e) {
    error.value = e instanceof Error ? e.message : "登录失败";
  } finally {
    loading.value = false;
  }
}
</script>

<template>
  <div class="login-wrap">
    <form class="login-card" @submit.prevent="submit">
      <div class="row-gap" style="margin-bottom: 14px">
        <div class="brand-badge">GM</div>
        <div>
          <h2 style="margin: 0; font-size: 18px">NoneBot2 群管理后台</h2>
          <p class="page-subtitle" style="margin: 2px 0 0">
            统一决策引擎 · 多适配器执行层
          </p>
        </div>
      </div>

      <div class="field" style="margin-bottom: 12px">
        <label>管理员用户名</label>
        <input v-model="username" class="input" required autocomplete="username" />
      </div>
      <div class="field" style="margin-bottom: 16px">
        <label>密码</label>
        <input
          v-model="password"
          class="input"
          type="password"
          required
          autocomplete="current-password"
          placeholder="启动日志或 data/web_credentials.json 中查看"
        />
      </div>

      <p v-if="error" style="color: #fca5a5; margin: 0 0 12px; font-size: 13px">
        {{ error }}
      </p>

      <button class="btn btn-primary" style="width: 100%" :disabled="loading">
        {{ loading ? "登录中..." : "登录后台" }}
      </button>
    </form>
  </div>
</template>
