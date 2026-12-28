<script setup lang="ts">
import { computed, onMounted, ref } from "vue";
import { useRoute, useRouter } from "vue-router";
import { api, getToken, setToken } from "./api/client";

const route = useRoute();
const router = useRouter();
const username = ref("admin");

const isLoginPage = computed(() => route.name === "login");

onMounted(async () => {
  if (getToken()) {
    try {
      const me = await api.me();
      username.value = me.username;
    } catch {
      // handled by api client
    }
  }
});

function logout() {
  setToken("");
  router.push({ name: "login" });
}
</script>

<template>
  <router-view v-if="isLoginPage" />
  <div v-else class="layout">
    <aside class="sidebar">
      <div class="brand">
        <div class="brand-badge">GM</div>
        <span>群管理后台</span>
      </div>
      <router-link class="nav-item" to="/">总览看板</router-link>
      <router-link class="nav-item" to="/groups">分群配置</router-link>
      <router-link class="nav-item" to="/join-requests">入群审批</router-link>
      <router-link class="nav-item" to="/moderation">警告与日志</router-link>
      <router-link class="nav-item" to="/ai-config">AI 配置</router-link>
      <div class="sidebar-footer">
        <span>👤 {{ username }}</span>
        <button class="btn btn-secondary btn-sm" @click="logout">退出</button>
      </div>
    </aside>
    <main class="main">
      <router-view />
    </main>
  </div>
</template>
