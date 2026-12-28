import { createRouter, createWebHashHistory } from "vue-router";
import { getToken } from "../api/client";
import LoginView from "../views/LoginView.vue";
import DashboardView from "../views/DashboardView.vue";
import GroupConfigView from "../views/GroupConfigView.vue";
import JoinRequestsView from "../views/JoinRequestsView.vue";
import ModerationView from "../views/ModerationView.vue";
import AIConfigView from "../views/AIConfigView.vue";

const router = createRouter({
  history: createWebHashHistory(),
  routes: [
    { path: "/login", name: "login", component: LoginView, meta: { public: true } },
    { path: "/", name: "dashboard", component: DashboardView },
    { path: "/groups", name: "groups", component: GroupConfigView },
    { path: "/join-requests", name: "join-requests", component: JoinRequestsView },
    { path: "/moderation", name: "moderation", component: ModerationView },
    { path: "/ai-config", name: "ai-config", component: AIConfigView },
  ],
});

router.beforeEach((to) => {
  if (!to.meta.public && !getToken()) {
    return { name: "login" };
  }
  if (to.name === "login" && getToken()) {
    return { name: "dashboard" };
  }
  return true;
});

export default router;
