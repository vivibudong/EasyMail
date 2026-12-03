<template>
  <AppLayout title="系统设置" description="按模块管理导入规则、阅读偏好、通知与自动任务。">
    <div class="mx-auto grid max-w-6xl gap-5 lg:grid-cols-[200px_minmax(0,1fr)]">
      <aside class="card h-fit p-2.5">
        <div class="space-y-4">
          <div v-for="group in sectionGroups" :key="group.title" class="space-y-0.5">
            <div class="px-2.5 pb-1 text-[11px] font-semibold text-gray-400 dark:text-dark-500">
              {{ group.title }}
            </div>
            <button
              v-for="item in group.items"
              :key="item.key"
              class="flex w-full items-center rounded-lg px-2.5 py-2 text-left text-[13px] transition-colors"
              :class="
                currentSection === item.key
                  ? 'bg-primary-50 font-medium text-primary-700 dark:bg-primary-900/20 dark:text-primary-300'
                  : 'text-gray-600 hover:bg-gray-50 dark:text-dark-300 dark:hover:bg-dark-800/60'
              "
              @click="switchSection(item.key)"
            >
              <span>{{ item.label }}</span>
            </button>
          </div>
        </div>
      </aside>

      <div class="space-y-6">
        <section v-if="currentSection === 'import'" class="card">
          <div class="card-header">
            <h2 class="text-lg font-semibold text-gray-900 dark:text-white">导入规则</h2>
            <p class="mt-1 text-sm text-gray-500 dark:text-dark-400">
              配置文本导入行为和分隔符规则。
            </p>
          </div>

          <div class="card-body grid gap-5">
            <label class="space-y-2">
              <span class="input-label mb-0">注释前缀</span>
              <input v-model="form.txt_comment_prefix" class="input" type="text" />
            </label>

            <div class="space-y-2">
              <span class="input-label mb-0">邮箱导入分隔符</span>
              <div class="rounded-xl border border-gray-200 p-3 dark:border-dark-700">
                <div class="mb-3 flex flex-wrap gap-2">
                  <span
                    v-for="(item, index) in form.import_delimiters"
                    :key="`${item}-${index}`"
                    class="inline-flex items-center gap-2 rounded-full bg-sky-50 px-3 py-1 text-xs text-sky-700 dark:bg-sky-900/20 dark:text-sky-300"
                  >
                    {{ item }}
                    <button class="text-sky-500 hover:text-sky-700" @click="removeDelimiter(index)">×</button>
                  </span>
                </div>
                <div class="flex gap-2">
                  <input v-model="newDelimiter" class="input" type="text" placeholder="例如：||、;、TAB" />
                  <button class="btn btn-secondary" @click="addDelimiter">添加</button>
                </div>
                <p class="mt-2 text-xs text-gray-500 dark:text-dark-400">
                  导入时会自动尝试这些分隔符，并自动忽略前后的空格；旧格式中的 `\\|\\|`、`-{3,}` 也会自动兼容。
                </p>
              </div>
            </div>
          </div>

          <div class="card-footer flex flex-wrap gap-3">
            <label class="inline-flex items-center gap-2 text-sm text-gray-700 dark:text-dark-300">
              <input v-model="form.txt_skip_first_line" type="checkbox" />
              导入时跳过首行
            </label>
          </div>
        </section>

        <section v-else-if="currentSection === 'reading'" class="card">
          <div class="card-header">
            <h2 class="text-lg font-semibold text-gray-900 dark:text-white">阅读偏好</h2>
            <p class="mt-1 text-sm text-gray-500 dark:text-dark-400">
              控制打开邮件后的阅读行为。
            </p>
          </div>

          <div class="card-body">
            <label class="inline-flex items-center gap-2 text-sm text-gray-700 dark:text-dark-300">
              <input v-model="form.mark_read_on_open" type="checkbox" />
              点击邮件后自动标记为已读
            </label>
          </div>
        </section>

        <section v-else-if="currentSection === 'translate'" class="card">
          <div class="card-header">
            <h2 class="text-lg font-semibold text-gray-900 dark:text-white">翻译配置</h2>
            <p class="mt-1 text-sm text-gray-500 dark:text-dark-400">
              默认使用免费聚合翻译（Google POST 分段 + 备用通道 / MyMemory 自动降级），也可通过下拉菜单切换官方翻译 API。
            </p>
          </div>

          <div class="card-body grid gap-5 md:grid-cols-2">
            <label class="space-y-2 md:col-span-2">
              <span class="input-label mb-0">翻译引擎</span>
              <select v-model="form.translate_provider" class="input">
                <option
                  v-for="provider in translateProviders"
                  :key="provider.id"
                  :value="provider.id"
                >
                  {{ provider.label }}
                </option>
              </select>
              <p v-if="selectedTranslateProvider" class="text-xs text-gray-500 dark:text-dark-400">
                {{ selectedTranslateProvider.description }}
              </p>
            </label>

            <template v-if="selectedTranslateProvider?.requires_api_key">
              <label class="space-y-2 md:col-span-2">
                <div class="flex flex-wrap items-center justify-between gap-2">
                  <span class="input-label mb-0">API Key</span>
                  <div v-if="form.translate_has_api_key && !form.clear_translate_api_key" class="flex items-center gap-2 text-xs">
                    <span class="rounded-full bg-emerald-50 px-2.5 py-0.5 font-mono text-emerald-700 dark:bg-emerald-900/20 dark:text-emerald-300">
                      已加密保存：{{ form.translate_api_key_masked || '********' }}
                    </span>
                    <button
                      type="button"
                      class="text-red-500 hover:underline"
                      @click="form.clear_translate_api_key = true; form.translate_api_key = ''"
                    >
                      清除密钥
                    </button>
                  </div>
                  <span v-else-if="form.clear_translate_api_key" class="text-xs text-amber-600 dark:text-amber-400">
                    保存后将清空已存 API Key
                  </span>
                </div>
                <div class="flex gap-2">
                  <input
                    v-model.trim="form.translate_api_key"
                    class="input flex-1 font-mono text-xs"
                    :type="showTranslateApiKey ? 'text' : 'password'"
                    autocomplete="off"
                    :placeholder="form.translate_has_api_key && !form.clear_translate_api_key ? '留空则保持当前已加密密钥不变，输入新值可替换' : '请填写所选翻译服务的官方 API Key'"
                    @input="() => { if (form.translate_api_key) form.clear_translate_api_key = false }"
                  />
                  <button
                    type="button"
                    class="btn btn-secondary btn-sm shrink-0"
                    @click="showTranslateApiKey = !showTranslateApiKey"
                  >
                    {{ showTranslateApiKey ? '隐藏' : '显示' }}
                  </button>
                </div>
              </label>

              <label v-if="selectedTranslateProvider.models.length" class="space-y-2 md:col-span-2">
                <span class="input-label mb-0">翻译模型</span>
                <select v-model="form.translate_model" class="input">
                  <option
                    v-for="modelName in selectedTranslateProvider.models"
                    :key="modelName"
                    :value="modelName"
                  >
                    {{ modelName }}
                  </option>
                </select>
              </label>

              <label class="inline-flex items-center gap-2 text-sm text-gray-700 dark:text-dark-300 md:col-span-2">
                <input v-model="form.translate_fallback_to_free" type="checkbox" />
                自定义 API 调用失败或未填写密钥时，自动降级到免费聚合翻译
              </label>
            </template>

            <div class="space-y-2 rounded-xl border border-gray-200 bg-gray-50/70 p-4 dark:border-dark-700 dark:bg-dark-800/50 md:col-span-2">
              <div class="text-xs font-semibold text-gray-700 dark:text-dark-200">
                常用翻译 API 申请与官方文档
              </div>
              <div class="grid gap-2 sm:grid-cols-2">
                <a
                  v-for="link in translateApiDocLinks"
                  :key="link.label"
                  :href="link.url"
                  target="_blank"
                  rel="noopener noreferrer"
                  class="flex items-center justify-between rounded-lg border border-gray-200 bg-white px-3 py-2 text-xs text-sky-700 transition-colors hover:border-sky-300 hover:bg-sky-50/60 dark:border-dark-700 dark:bg-dark-800 dark:text-sky-300 dark:hover:border-sky-700"
                >
                  <span>
                    <span class="block font-medium">{{ link.label }}</span>
                    <span class="mt-0.5 block text-[11px] text-gray-500 dark:text-dark-400">{{ link.note }}</span>
                  </span>
                  <span class="ml-2 shrink-0 text-[11px]">前往 ↗</span>
                </a>
              </div>
            </div>
          </div>

          <div class="card-footer space-y-3">
            <div class="flex flex-wrap items-center gap-3">
              <button class="btn btn-secondary" :disabled="testingTranslation" @click="handleTestTranslation">
                {{ testingTranslation ? '测试中...' : '测试翻译' }}
              </button>
              <div class="text-xs text-gray-500 dark:text-dark-400">
                测试将直接验证当前选中的翻译引擎与密钥（测试时不做静默降级）。
              </div>
            </div>
            <div
              v-if="translateTestResult"
              class="rounded-xl border border-emerald-200 bg-emerald-50/70 px-3 py-2 text-xs text-emerald-800 dark:border-emerald-900/50 dark:bg-emerald-900/10 dark:text-emerald-200"
            >
              {{ translateTestResult }}
            </div>
          </div>
        </section>

        <section v-else-if="currentSection === 'oauth'" class="card">
          <div class="card-header">
            <h2 class="text-lg font-semibold text-gray-900 dark:text-white">微软授权配置</h2>
            <p class="mt-1 text-sm text-gray-500 dark:text-dark-400">
              用于手动授权添加邮箱。这里的配置会被完整备份并在恢复时还原。
            </p>
          </div>

          <div class="card-body grid gap-4 md:grid-cols-2">
            <label class="space-y-2">
              <span class="input-label mb-0">Client ID</span>
              <input v-model="form.oauth_client_id" class="input" type="text" placeholder="你自己的 Azure 应用 Client ID" />
            </label>
            <label class="space-y-2">
              <span class="input-label mb-0">Redirect URI</span>
              <input v-model="form.oauth_redirect_uri" class="input" type="text" placeholder="例如：http://localhost:8765/callback" />
            </label>
          </div>

          <div class="card-footer">
            <div class="space-y-2 text-xs leading-6 text-gray-500 dark:text-dark-400">
              <p>这里填写的 Client ID 与 Redirect URI 必须和 Azure 应用注册中的配置完全一致。</p>
              <p>推荐将 `http://localhost:8765/callback` 注册到“移动和桌面应用程序”平台，并授予 `offline_access openid profile email User.Read Mail.Read`。</p>
              <p>授权完成后页面打不开是正常现象，只需要复制浏览器地址栏完整回调地址即可。</p>
            </div>
          </div>
        </section>

        <section v-else-if="currentSection === 'notifications'" class="card">
          <div class="card-header">
            <h2 class="text-lg font-semibold text-gray-900 dark:text-white">通知配置</h2>
            <p class="mt-1 text-sm text-gray-500 dark:text-dark-400">
              配置 Telegram Bot 通知、监听范围与汇总频率。
            </p>
          </div>

          <div class="card-body grid gap-5 md:grid-cols-2">
            <label class="inline-flex items-center gap-2 text-sm text-gray-700 dark:text-dark-300 md:col-span-2">
              <input v-model="form.telegram_enabled" type="checkbox" />
              启用 Telegram 通知
            </label>

            <label class="space-y-2">
              <div class="flex flex-wrap items-center justify-between gap-2">
                <span class="input-label mb-0">Telegram Bot Token</span>
                <div v-if="form.telegram_has_bot_token && !form.clear_telegram_bot_token" class="flex items-center gap-2 text-xs">
                  <span class="rounded-full bg-emerald-50 px-2 py-0.5 font-mono text-[11px] text-emerald-700 dark:bg-emerald-900/20 dark:text-emerald-300">
                    已加密：{{ form.telegram_bot_token_masked || '********' }}
                  </span>
                  <button
                    type="button"
                    class="text-red-500 hover:underline"
                    @click="form.clear_telegram_bot_token = true; form.telegram_bot_token = ''"
                  >
                    清除
                  </button>
                </div>
                <span v-else-if="form.clear_telegram_bot_token" class="text-xs text-amber-600 dark:text-amber-400">
                  保存后清空
                </span>
              </div>
              <input
                v-model="form.telegram_bot_token"
                class="input font-mono text-xs"
                type="password"
                autocomplete="off"
                :placeholder="form.telegram_has_bot_token && !form.clear_telegram_bot_token ? '留空保持已加密 Token 不变，输入新值可替换' : '123456:ABC...'"
                @input="() => { if (form.telegram_bot_token) form.clear_telegram_bot_token = false }"
              />
            </label>

            <label class="space-y-2">
              <span class="input-label mb-0">Telegram Chat ID</span>
              <input v-model="form.telegram_chat_id" class="input" type="text" placeholder="例如：123456789" />
            </label>

            <label class="space-y-2">
              <span class="input-label mb-0">新邮件通知模式</span>
              <select v-model="form.telegram_mail_mode" class="input">
                <option value="off">关闭</option>
                <option value="instant">实时逐封</option>
                <option value="hourly">每小时汇总</option>
              </select>
            </label>

            <div class="space-y-2 md:col-span-2">
              <span class="input-label mb-0">监听分组</span>
              <div class="rounded-xl border border-gray-200 p-3 dark:border-dark-700">
                <div class="flex flex-wrap gap-2">
                  <label
                    v-for="group in notificationGroupOptions"
                    :key="group.value"
                    class="inline-flex items-center gap-2 rounded-full border border-gray-200 px-3 py-1.5 text-xs text-gray-700 dark:border-dark-700 dark:text-dark-200"
                  >
                    <input v-model="form.telegram_mail_groups" :value="group.value" type="checkbox" />
                    {{ group.label }}
                  </label>
                </div>
                <p class="mt-2 text-xs text-gray-500 dark:text-dark-400">
                  只监听勾选分组中的邮箱；不勾选任何分组时，不发送新邮件通知。
                </p>
              </div>
            </div>

            <label class="space-y-2">
              <span class="input-label mb-0">汇总周期（分钟）</span>
              <input
                v-model.number="form.telegram_mail_summary_minutes"
                class="input"
                type="number"
                min="5"
                :disabled="form.telegram_mail_mode !== 'hourly'"
              />
            </label>

            <label class="inline-flex items-center gap-2 text-sm text-gray-700 dark:text-dark-300">
              <input v-model="form.telegram_notify_backup" type="checkbox" />
              备份成功后发送通知
            </label>

            <div class="border-t border-gray-100 pt-5 dark:border-dark-700 md:col-span-2">
              <div class="mb-3 flex flex-wrap items-center justify-between gap-2">
                <div>
                  <h3 class="text-sm font-semibold text-gray-900 dark:text-white">推送格式与 Telegram 互动融合</h3>
                  <p class="mt-0.5 text-xs text-gray-500 dark:text-dark-400">
                    开启后，新邮件推送下方将附带交互按钮，可直接在 TG 中展开正文、一键翻译、下载附件、标星、已读或删除邮件。
                  </p>
                </div>
              </div>

              <div class="grid gap-4 md:grid-cols-2">
                <label class="space-y-1.5">
                  <span class="input-label mb-0">推送文本格式</span>
                  <select v-model="form.telegram_parse_mode" class="input text-sm">
                    <option value="HTML">HTML 富文本（推荐：支持加粗与点击复制验证码）</option>
                    <option value="plain">纯文本（Plain Text）</option>
                  </select>
                </label>

                <label class="space-y-1.5">
                  <span class="input-label mb-0">TG 展开正文最大字数（400 ~ 3200）</span>
                  <input
                    v-model.number="form.telegram_body_max_chars"
                    class="input"
                    type="number"
                    min="400"
                    max="3200"
                    step="100"
                  />
                </label>

                <label class="inline-flex items-center gap-2 text-sm text-gray-700 dark:text-dark-300 md:col-span-2">
                  <input v-model="form.telegram_translate_subject" type="checkbox" />
                  自动翻译外语邮件主题（非中文主题自动译为中文并在括号内附带原文，实时推送与每小时汇总均生效）
                </label>

                <label class="inline-flex items-center gap-2 text-sm text-gray-700 dark:text-dark-300 md:col-span-2">
                  <input v-model="form.telegram_interactive_enabled" type="checkbox" />
                  启用 Telegram 互动按钮与 Bot 快捷指令（免 Webhook，通过长轮询自动响应）
                </label>

                <div v-if="form.telegram_interactive_enabled" class="space-y-2 md:col-span-2">
                  <span class="input-label mb-0">消息下方显示的互动按钮</span>
                  <div class="grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
                    <label
                      v-for="btn in notificationMeta.button_options"
                      :key="btn.id"
                      class="flex cursor-pointer items-start gap-2 rounded-xl border border-gray-200 px-3 py-2 text-xs transition-colors hover:bg-gray-50 dark:border-dark-700 dark:hover:bg-dark-800/60"
                    >
                      <input
                        v-model="form.telegram_buttons"
                        :value="btn.id"
                        type="checkbox"
                        class="mt-0.5 shrink-0"
                      />
                      <span class="min-w-0">
                        <span class="block font-medium text-gray-900 dark:text-white">{{ btn.label }}</span>
                        <span class="mt-0.5 block text-[11px] leading-4 text-gray-500 dark:text-dark-400">
                          {{ btn.description }}
                        </span>
                      </span>
                    </label>
                  </div>
                  <div class="rounded-xl border border-sky-100 bg-sky-50/70 px-3 py-2 text-[11px] leading-5 text-sky-800 dark:border-sky-900/50 dark:bg-sky-900/15 dark:text-sky-200">
                    <strong>内置 Bot 快捷指令（仅响应上方配置的 Chat ID）：</strong>
                    <code class="mx-1 font-mono">/status</code> 查看运行状态 ·
                    <code class="mx-1 font-mono">/latest</code> 获取最近 5 封邮件（带操作按钮） ·
                    <code class="mx-1 font-mono">/receive 邮箱|all</code> 远程触发收件 ·
                    <code class="mx-1 font-mono">/help</code> 帮助
                  </div>
                </div>
              </div>
            </div>

            <div class="border-t border-gray-100 pt-5 dark:border-dark-700 md:col-span-2">
              <div class="mb-3 flex flex-wrap items-center justify-between gap-2">
                <div>
                  <h3 class="text-sm font-semibold text-gray-900 dark:text-white">自定义实时新邮件模板</h3>
                  <p class="mt-0.5 text-xs text-gray-500 dark:text-dark-400">
                    留空将使用默认模板。点击下方变量胶囊可直接插入光标位置；HTML 模式下可使用
                    <code class="font-mono">&lt;b&gt;</code>、<code class="font-mono">&lt;i&gt;</code>、<code class="font-mono">&lt;code&gt;</code> 标签。
                  </p>
                </div>
                <button type="button" class="btn btn-secondary btn-sm" @click="resetInstantTemplate">
                  填入默认模板
                </button>
              </div>

              <div class="mb-2.5 flex flex-wrap gap-1.5">
                <button
                  v-for="item in notificationMeta.variables"
                  :key="item.key"
                  type="button"
                  class="rounded-full border border-gray-200 bg-gray-50 px-2.5 py-1 text-[11px] text-gray-700 transition-colors hover:border-primary-300 hover:bg-primary-50 hover:text-primary-700 dark:border-dark-700 dark:bg-dark-800 dark:text-dark-200 dark:hover:border-primary-700 dark:hover:bg-primary-900/20"
                  :title="`示例：${item.example}`"
                  @click="insertTemplateVariable(item.key)"
                >
                  <span class="font-mono font-semibold">{{ item.key }}</span>
                  <span class="ml-1 opacity-75">{{ item.label }}</span>
                </button>
              </div>

              <div class="grid gap-4 lg:grid-cols-2">
                <div class="space-y-1.5">
                  <span class="text-xs font-medium text-gray-600 dark:text-dark-300">模板编辑</span>
                  <textarea
                    ref="instantTemplateInput"
                    v-model="form.telegram_instant_template"
                    class="input min-h-48 font-mono text-xs leading-5"
                    :placeholder="notificationMeta.default_instant_template"
                  ></textarea>
                  <div
                    v-if="instantTemplateHtmlWarning"
                    class="rounded-lg border border-amber-200 bg-amber-50 px-2.5 py-1.5 text-[11px] text-amber-800 dark:border-amber-800/60 dark:bg-amber-900/20 dark:text-amber-200"
                  >
                    {{ instantTemplateHtmlWarning }}
                  </div>
                </div>

                <div class="space-y-1.5">
                  <span class="text-xs font-medium text-gray-600 dark:text-dark-300">实时效果预览（模拟新邮件）</span>
                  <div class="rounded-2xl border border-gray-200 bg-[#f0f4f8] p-3 dark:border-dark-700 dark:bg-dark-900/80">
                    <div
                      class="whitespace-pre-wrap break-words rounded-xl bg-white px-3.5 py-2.5 text-xs leading-6 text-gray-800 shadow-sm dark:bg-dark-800 dark:text-dark-100"
                      v-html="renderedNotificationPreviewHtml"
                    ></div>
                    <div
                      v-if="form.telegram_interactive_enabled && previewButtonRows.length"
                      class="mt-1.5 space-y-1"
                    >
                      <div
                        v-for="(row, rIdx) in previewButtonRows"
                        :key="rIdx"
                        class="flex gap-1"
                      >
                        <div
                          v-for="label in row"
                          :key="label"
                          class="flex-1 rounded-lg bg-sky-500/15 py-1.5 text-center text-[11px] font-medium text-sky-700 dark:bg-sky-400/15 dark:text-sky-300"
                        >
                          {{ label }}
                        </div>
                      </div>
                    </div>
                  </div>
                </div>
              </div>

              <details class="mt-4 rounded-xl border border-gray-200 px-4 py-3 dark:border-dark-700">
                <summary class="cursor-pointer select-none text-xs font-semibold text-gray-700 dark:text-dark-200">
                  高级：自定义「每小时汇总」通知模板（点击展开）
                </summary>
                <div class="mt-3 space-y-3">
                  <div class="flex items-center justify-between gap-2">
                    <span class="text-xs text-gray-500 dark:text-dark-400">
                      汇总头部可用变量：
                      <code
                        v-for="sv in notificationMeta.summary_variables"
                        :key="sv.key"
                        class="mx-1 rounded bg-gray-100 px-1 py-0.5 font-mono text-[11px] dark:bg-dark-800"
                      >{{ sv.key }}</code>
                    </span>
                    <button type="button" class="btn btn-secondary btn-sm" @click="resetSummaryTemplates">
                      填入默认汇总模板
                    </button>
                  </div>
                  <div class="grid gap-3 md:grid-cols-2">
                    <label class="space-y-1.5">
                      <span class="text-xs font-medium text-gray-600 dark:text-dark-300">汇总整体框架模板</span>
                      <textarea
                        v-model="form.telegram_summary_header_template"
                        class="input min-h-32 font-mono text-xs leading-5"
                        :placeholder="notificationMeta.default_summary_header_template"
                      ></textarea>
                    </label>
                    <label class="space-y-1.5">
                      <span class="text-xs font-medium text-gray-600 dark:text-dark-300">单条邮件项模板（填入 {items}）</span>
                      <textarea
                        v-model="form.telegram_summary_item_template"
                        class="input min-h-32 font-mono text-xs leading-5"
                        :placeholder="notificationMeta.default_summary_item_template"
                      ></textarea>
                    </label>
                  </div>
                </div>
              </details>
            </div>
          </div>

          <div class="card-footer flex flex-wrap items-center gap-3">
            <button class="btn btn-secondary" :disabled="testingNotification" @click="handleTestNotification">
              {{ testingNotification ? '发送中...' : '保存并发送测试通知' }}
            </button>
            <div class="text-xs text-gray-500 dark:text-dark-400">
              测试通知会使用当前模板并附带可点击演示的互动按钮，点击按钮可现场测试正文展开与翻译效果。
            </div>
          </div>
        </section>

        <section v-else-if="currentSection === 'auto_receive'" class="card">
          <div class="card-header">
            <h2 class="text-lg font-semibold text-gray-900 dark:text-white">自动收件</h2>
            <p class="mt-1 text-sm text-gray-500 dark:text-dark-400">
              按分组独立配置自动收件频率。设为 0 表示永不自动收件（仅手动触发），建议非 0 间隔从 30 分钟起步以降低风控风险。
            </p>
          </div>

          <div class="card-body space-y-5">
            <div class="grid gap-4 md:grid-cols-2">
              <label class="inline-flex items-center gap-2 text-sm text-gray-700 dark:text-dark-300 md:col-span-2">
                <input v-model="form.auto_receive_enabled" type="checkbox" />
                启用定时自动收件
              </label>

              <label class="space-y-2">
                <span class="input-label mb-0">默认收件间隔（分钟，0 表示永不，非 0 最低 30）</span>
                <input
                  v-model.number="form.auto_receive_interval_minutes"
                  class="input"
                  type="number"
                  min="0"
                  step="5"
                  @blur="normalizeDefaultReceiveInterval"
                />
              </label>

              <div class="flex flex-col justify-center gap-2 text-sm text-gray-700 dark:text-dark-300">
                <label class="inline-flex items-center gap-2">
                  <input v-model="form.auto_receive_pause_failed" type="checkbox" />
                  认证/收信失败的账号暂停自动收件（恢复正常后自动继续）
                </label>
                <label class="inline-flex items-center gap-2">
                  <input v-model="form.auto_receive_incremental" type="checkbox" />
                  启用安全增量拉取（Graph 自动走 messages/delta 增量游标 + IMAP UID 增量，不漏件）
                </label>
              </div>
            </div>

            <div class="space-y-2">
              <div class="flex flex-wrap items-center justify-between gap-2">
                <span class="input-label mb-0">按分组独立设置收件间隔（最低支持 1 分钟，0 表示仅手动）</span>
                <span class="text-xs text-gray-500 dark:text-dark-400">
                  留空则跟随默认间隔（{{ form.auto_receive_interval_minutes <= 0 ? '永不自动收件' : `每 ${form.auto_receive_interval_minutes} 分钟` }}）；1~5 分钟高频建议仅用于 ≤100 账号的重点/私有分组
                </span>
              </div>
              <div class="overflow-x-auto rounded-2xl border border-gray-100 dark:border-dark-700">
                <table class="min-w-full text-left text-sm">
                  <thead class="bg-gray-50 text-xs text-gray-500 dark:bg-dark-800 dark:text-dark-400">
                    <tr>
                      <th class="px-4 py-3">分组</th>
                      <th class="px-4 py-3">当前生效策略</th>
                      <th class="px-4 py-3">独立间隔（分钟）</th>
                    </tr>
                  </thead>
                  <tbody class="divide-y divide-gray-100 dark:divide-dark-700">
                    <tr v-for="group in autoReceiveGroupRows" :key="group.name">
                      <td class="px-4 py-3 font-medium text-gray-900 dark:text-white">
                        <span class="inline-flex items-center gap-2">
                          <span
                            class="inline-block h-2.5 w-2.5 rounded-full"
                            :style="{ backgroundColor: group.color }"
                          ></span>
                          <span>{{ group.name }}</span>
                          <span
                            v-if="group.locked"
                            class="rounded-full bg-amber-50 px-2 py-0.5 text-[10px] text-amber-700 dark:bg-amber-900/20 dark:text-amber-300"
                          >
                            已上锁
                          </span>
                        </span>
                      </td>
                      <td class="px-4 py-3 text-xs text-gray-600 dark:text-dark-300">
                        {{ describeGroupReceivePolicy(group.name) }}
                      </td>
                      <td class="px-4 py-3">
                        <input
                          class="input w-32 py-1.5 text-xs"
                          type="number"
                          min="0"
                          max="10080"
                          step="1"
                          placeholder="跟随默认"
                          :value="getGroupReceiveIntervalInput(group.name)"
                          @input="onGroupReceiveIntervalInput(group.name, ($event.target as HTMLInputElement).value)"
                          @blur="normalizeGroupReceiveInterval(group.name)"
                        />
                      </td>
                    </tr>
                  </tbody>
                </table>
              </div>
            </div>
          </div>
        </section>

        <section v-else-if="currentSection === 'refresh'" class="card">
          <div class="card-header">
            <h2 class="text-lg font-semibold text-gray-900 dark:text-white">邮箱刷新</h2>
            <p class="mt-1 text-sm text-gray-500 dark:text-dark-400">
              管理启动登录行为与定时 Token 续期刷新任务（自动收件请前往左侧「自动收件」页面按分组配置）。
            </p>
          </div>

          <div class="card-body grid gap-5 md:grid-cols-2">
            <label class="inline-flex items-center gap-2 text-sm text-gray-700 dark:text-dark-300 md:col-span-2">
              <input v-model="form.startup_auto_login" type="checkbox" />
              后端启动后仅对未登录或失败的账号自动登录（已登录账号自动保留登录态）
            </label>
            <label class="inline-flex items-center gap-2 text-sm text-gray-700 dark:text-dark-300 md:col-span-2">
              <input v-model="form.token_refresh_enabled" type="checkbox" />
              启用定时 Token 保活刷新
            </label>
            <label class="space-y-2">
              <span class="input-label mb-0">刷新策略</span>
              <select v-model="form.token_refresh_mode" class="input text-sm">
                <option value="expiry">按到期窗口每日检查（推荐）</option>
                <option value="interval">固定周期全量刷新</option>
              </select>
              <span class="input-hint block">
                {{
                  form.token_refresh_mode === 'expiry'
                    ? '每天检查预计临近到期的 OAuth 账号；若微软未下发新令牌则保留原到期锚点，次日自动继续尝试。'
                    : '每隔固定分钟数对全部 OAuth 账号执行一次刷新。'
                }}
              </span>
            </label>
            <label v-if="form.token_refresh_mode === 'expiry'" class="space-y-2">
              <span class="input-label mb-0">提前刷新窗口（天）</span>
              <input
                v-model.number="form.token_refresh_window_days"
                class="input"
                type="number"
                min="1"
                max="60"
              />
              <span class="input-hint block">距离预计到期 ≤ 该天数的账号将进入每日刷新队列（默认 7 天）。</span>
            </label>
            <label v-else class="space-y-2">
              <span class="input-label mb-0">Token 刷新间隔（分钟）</span>
              <input v-model.number="form.token_refresh_interval_minutes" class="input" type="number" min="5" />
            </label>
            <label
              v-if="form.token_refresh_mode === 'expiry'"
              class="inline-flex items-center gap-2 text-sm text-gray-700 dark:text-dark-300 md:col-span-2"
            >
              <input v-model="form.token_refresh_include_unknown_expiry" type="checkbox" />
              到期时间未知的存量账号也纳入每日到期刷新检查
            </label>
          </div>

          <div class="card-footer space-y-4">
            <div class="flex flex-wrap gap-3">
              <button class="btn btn-primary btn-sm" :disabled="runningTokenRefresh" @click="handleRunTokenRefresh(true)">
                {{ runningTokenRefresh ? '执行中...' : '立即检查到期窗口账号' }}
              </button>
              <button class="btn btn-secondary btn-sm" :disabled="runningTokenRefresh" @click="handleRunTokenRefresh(false)">
                {{ runningTokenRefresh ? '执行中...' : '立即全量刷新 Token' }}
              </button>
            </div>
            <div class="space-y-2">
              <div class="text-sm font-medium text-gray-900 dark:text-white">Token 刷新历史</div>
              <div class="max-h-72 space-y-2 overflow-y-auto">
                <div
                  v-for="item in tokenRefreshHistory"
                  :key="item.id"
                  class="rounded-xl border border-gray-100 px-3 py-2 text-xs dark:border-dark-700"
                >
                  <div class="flex items-center justify-between gap-2">
                    <span class="font-medium text-gray-900 dark:text-white">{{ item.created_at }}</span>
                    <span class="text-gray-500 dark:text-dark-400">{{ item.trigger_source }}</span>
                  </div>
                  <div class="mt-1 flex flex-wrap items-center gap-2 text-gray-500 dark:text-dark-400">
                    <span class="text-emerald-600 dark:text-emerald-400">
                      已轮换 {{ item.payload.rotated_count ?? 0 }}
                    </span>
                    <span>·</span>
                    <span>
                      未轮换成功 {{ item.payload.verified_unrotated_count ?? item.payload.success_count ?? 0 }}
                    </span>
                    <span>·</span>
                    <span :class="(item.payload.failed_count || 0) > 0 ? 'text-red-500 dark:text-red-400' : ''">
                      失败 {{ item.payload.failed_count || 0 }}
                    </span>
                    <template v-if="item.payload.skipped_count">
                      <span>·</span>
                      <span>跳过未到期 {{ item.payload.skipped_count }}</span>
                    </template>
                  </div>
                </div>
                <div v-if="!tokenRefreshHistory.length" class="text-xs text-gray-500 dark:text-dark-400">
                  暂无刷新历史
                </div>
              </div>
            </div>
          </div>
        </section>

        <section v-else-if="currentSection === 'backup'" class="card">
          <div class="card-header">
            <h2 class="text-lg font-semibold text-gray-900 dark:text-white">备份</h2>
            <p class="mt-1 text-sm text-gray-500 dark:text-dark-400">
              管理自动备份、完整备份 ZIP 及恢复流程。
            </p>
          </div>

          <div class="card-body grid gap-5 md:grid-cols-2">
            <label class="inline-flex items-center gap-2 text-sm text-gray-700 dark:text-dark-300 md:col-span-2">
              <input v-model="form.backup_enabled" type="checkbox" />
              启用定期备份
            </label>
            <label class="space-y-2">
              <span class="input-label mb-0">备份间隔（分钟）</span>
              <input v-model.number="form.backup_interval_minutes" class="input" type="number" min="10" />
            </label>
            <label class="space-y-2">
              <span class="input-label mb-0">最大保留份数</span>
              <input v-model.number="form.backup_keep_count" class="input" type="number" min="1" />
            </label>
            <label class="space-y-2 md:col-span-2">
              <span class="input-label mb-0">备份目录</span>
              <input v-model="form.backup_directory" class="input" type="text" />
            </label>
            <label class="inline-flex items-center gap-2 text-sm text-gray-700 dark:text-dark-300 md:col-span-2">
              <input v-model="form.backup_include_plaintext" type="checkbox" />
              备份 ZIP 中额外附带明文 accounts-plain.txt（默认关闭，推荐仅使用 AES-256-GCM 密文备份）
            </label>
          </div>

          <div class="card-footer space-y-4">
            <div class="flex flex-wrap gap-3">
              <button class="btn btn-secondary" :disabled="runningBackup" @click="handleRunBackup">
                {{ runningBackup ? '执行中...' : '立即备份账号' }}
              </button>
              <button class="btn btn-secondary" @click="restoreBackupInput?.click()">恢复备份</button>
              <input
                ref="restoreBackupInput"
                class="hidden"
                type="file"
                accept=".zip,application/zip"
                @change="handleRestoreBackupFile"
              />
            </div>
            <div class="space-y-2 text-xs leading-6 text-gray-500 dark:text-dark-400">
              <p>完整备份会生成一个权限为 0600 的 ZIP，账号凭据与第三方密钥默认以 AES-256-GCM（enc:v1:）密文保存；恢复时请确保保留同一主密钥（EASYMAIL_MASTER_KEY / data/master.key），同时兼容恢复历史明文备份。</p>
              <p>恢复时不会恢复邮件缓存与已读状态，仅恢复账号与设置，并自动跳过已锁定分组的重新登录。</p>
            </div>
          </div>
        </section>

        <section v-else-if="currentSection === 'proxies'" class="space-y-6">
          <div class="card">
            <div class="card-header">
              <h2 class="text-lg font-semibold text-gray-900 dark:text-white">代理服务器管理</h2>
              <p class="mt-1 text-sm text-gray-500 dark:text-dark-400">
                支持 HTTP / HTTPS / SOCKS5 / SOCKS4 代理，可按单个邮箱或分组绑定，也可供 MCP OAuth 读取客户端元数据（CIMD）时使用；代理密码经 AES-256-GCM 静态加密。
              </p>
            </div>

            <div class="card-body space-y-5">
              <div class="grid gap-3 md:grid-cols-6">
                <label class="space-y-1 md:col-span-2">
                  <span class="input-label mb-0">名称</span>
                  <input v-model.trim="proxyForm.name" class="input" type="text" placeholder="例如：美区住宅代理" />
                </label>
                <label class="space-y-1">
                  <span class="input-label mb-0">协议</span>
                  <select v-model="proxyForm.protocol" class="input">
                    <option value="socks5">SOCKS5</option>
                    <option value="http">HTTP</option>
                    <option value="https">HTTPS</option>
                    <option value="socks4">SOCKS4</option>
                  </select>
                </label>
                <label class="space-y-1 md:col-span-2">
                  <span class="input-label mb-0">主机地址</span>
                  <input v-model.trim="proxyForm.host" class="input font-mono text-xs" type="text" placeholder="127.0.0.1 或 proxy.example.com" />
                </label>
                <label class="space-y-1">
                  <span class="input-label mb-0">端口</span>
                  <input v-model.number="proxyForm.port" class="input" type="number" min="1" max="65535" placeholder="1080" />
                </label>
                <label class="space-y-1 md:col-span-3">
                  <span class="input-label mb-0">用户名（可选）</span>
                  <input v-model.trim="proxyForm.username" class="input" type="text" autocomplete="off" />
                </label>
                <label class="space-y-1 md:col-span-3">
                  <span class="input-label mb-0">密码（可选）</span>
                  <input
                    v-model="proxyForm.password"
                    class="input"
                    type="password"
                    autocomplete="off"
                    :placeholder="editingProxyId ? '留空保留原加密密码' : '无认证可留空'"
                  />
                </label>
              </div>

              <div class="flex flex-wrap items-center gap-2">
                <button class="btn btn-primary btn-sm" :disabled="savingProxy" @click="handleSaveProxy">
                  {{ savingProxy ? '保存中...' : editingProxyId ? '更新代理' : '添加代理' }}
                </button>
                <button v-if="editingProxyId" class="btn btn-secondary btn-sm" @click="resetProxyForm">
                  取消编辑
                </button>
              </div>

              <div class="overflow-x-auto rounded-2xl border border-gray-100 dark:border-dark-700">
                <table class="min-w-full text-left text-sm">
                  <thead class="bg-gray-50 text-xs text-gray-500 dark:bg-dark-800 dark:text-dark-400">
                    <tr>
                      <th class="px-4 py-3">名称</th>
                      <th class="px-4 py-3">地址</th>
                      <th class="px-4 py-3">认证</th>
                      <th class="px-4 py-3">绑定账号</th>
                      <th class="px-4 py-3">操作</th>
                    </tr>
                  </thead>
                  <tbody class="divide-y divide-gray-100 dark:divide-dark-700">
                    <tr v-for="item in proxies" :key="item.id">
                      <td class="px-4 py-3 font-medium text-gray-900 dark:text-white">{{ item.name }}</td>
                      <td class="px-4 py-3 font-mono text-xs text-gray-600 dark:text-dark-300">
                        {{ item.protocol }}://{{ item.host }}:{{ item.port }}
                      </td>
                      <td class="px-4 py-3 text-xs text-gray-500 dark:text-dark-400">
                        {{ item.username ? `${item.username}${item.has_password ? ' (已加密密码)' : ''}` : '无认证' }}
                      </td>
                      <td class="px-4 py-3 text-xs text-gray-500 dark:text-dark-400">{{ item.account_count }}</td>
                      <td class="px-4 py-3">
                        <div class="flex flex-wrap items-center gap-2">
                          <button
                            class="btn btn-secondary btn-sm"
                            :disabled="testingProxyId === item.id"
                            @click="handleTestProxy(item)"
                          >
                            {{ testingProxyId === item.id ? '测速中...' : '测试' }}
                          </button>
                          <button class="btn btn-secondary btn-sm" @click="startEditProxy(item)">编辑</button>
                          <button class="btn btn-danger btn-sm" @click="handleDeleteProxy(item)">删除</button>
                        </div>
                      </td>
                    </tr>
                    <tr v-if="!proxies.length">
                      <td colspan="5" class="px-4 py-6 text-center text-xs text-gray-500 dark:text-dark-400">
                        暂无代理配置。添加后可在下方按分组绑定，或在工作台账号右键「编辑账号」单独指定。
                      </td>
                    </tr>
                  </tbody>
                </table>
              </div>
            </div>
          </div>

          <div class="card">
            <div class="card-header">
              <h3 class="text-base font-semibold text-gray-900 dark:text-white">按分组默认代理</h3>
              <p class="mt-1 text-xs text-gray-500 dark:text-dark-400">
                账号未单独指定代理时，将自动沿用所属分组的代理配置（记得点击底部「保存设置」生效）。
              </p>
            </div>
            <div class="card-body grid gap-3 sm:grid-cols-2">
              <label
                v-for="groupName in proxyGroupNames"
                :key="groupName"
                class="flex items-center justify-between gap-3 rounded-xl border border-gray-200 px-3 py-2 dark:border-dark-700"
              >
                <span class="text-sm font-medium text-gray-700 dark:text-dark-200">{{ groupName }}</span>
                <select
                  class="input w-48 py-1 text-xs"
                  :value="form.group_proxy_ids?.[groupName] || ''"
                  @change="onGroupProxyChange(groupName, ($event.target as HTMLSelectElement).value)"
                >
                  <option value="">直连（不使用代理）</option>
                  <option v-for="p in proxies" :key="p.id" :value="p.id">
                    {{ p.name }} ({{ p.protocol }})
                  </option>
                </select>
              </label>
            </div>
          </div>
        </section>

        <section v-else-if="currentSection === 'mcp'" class="space-y-6">
          <div class="card">
            <div class="card-header">
              <h2 class="text-lg font-semibold text-gray-900 dark:text-white">远程 MCP 服务器与 OAuth 2.1（Meta Muse / ChatGPT / Claude / Grok）</h2>
              <p class="mt-1 text-sm text-gray-500 dark:text-dark-400">
                通过标准 Streamable HTTP MCP + OAuth 2.1，将 EasyMail 接入 Meta Muse、ChatGPT dots、Claude Duet、Grok Bot 等主动型 AI 助手（仅开放读信、查验证码、触发收件与标星/已读，绝不开放删信和发信）。
              </p>
            </div>

            <div class="card-body space-y-5">
              <div class="rounded-2xl border border-sky-200 bg-sky-50/70 p-4 dark:border-sky-900/50 dark:bg-sky-900/15">
                <div class="flex flex-wrap items-center justify-between gap-2">
                  <div>
                    <div class="text-xs font-semibold text-sky-900 dark:text-sky-200">远程 MCP 服务器地址</div>
                    <div class="mt-1 font-mono text-sm text-sky-700 dark:text-sky-300">{{ effectiveMcpEndpoint }}</div>
                  </div>
                  <button class="btn btn-secondary btn-sm" @click="copyText(effectiveMcpEndpoint, 'MCP 地址已复制')">
                    复制地址
                  </button>
                </div>
                <div class="mt-3 space-y-1 text-xs leading-5 text-sky-800/90 dark:text-sky-200/80">
                  <p><b>Meta Muse 接入步骤：</b>1) 下方开启 OAuth 并填写公网 HTTPS 域名；2) 在 Muse → Settings → Connectors → Add custom connector 粘贴上方 MCP 地址；3) 把 Muse 页面显示的回调 URL（Redirect URI）添加到下方客户端白名单并保存；4) 点击连接并跳转回 EasyMail 勾选权限与分组完成授权。</p>
                  <p><b>Claude Code / Cursor（免 OAuth）：</b>可直接在「API」页创建一个含 <code>read:accounts</code>、<code>read:mails</code>、<code>task:receive</code> 的 <code>em_xxx</code> Token，通过 <code>Authorization: Bearer em_xxx</code> 连接同一 MCP 地址。</p>
                </div>
              </div>

              <div class="grid gap-4 md:grid-cols-2">
                <label class="inline-flex items-center gap-2 text-sm font-medium text-gray-800 dark:text-dark-100 md:col-span-2">
                  <input v-model="mcpForm.enabled" type="checkbox" />
                  启用 MCP OAuth 2.1 授权服务器（保存后立即生效，无需重启）
                </label>

                <label class="space-y-1.5">
                  <span class="input-label mb-0">对外公网 HTTPS 地址（Issuer / PUBLIC_URL）</span>
                  <input
                    v-model.trim="mcpForm.public_url"
                    class="input font-mono text-xs"
                    type="url"
                    placeholder="https://mail.135247.xyz"
                  />
                  <span class="text-[11px] text-gray-500 dark:text-dark-400">只需协议与域名，不带末尾斜杠或 /mcp。</span>
                </label>

                <label class="space-y-1.5">
                  <span class="input-label mb-0">读取 CIMD / JWKS 时使用的出站代理（可选）</span>
                  <select v-model="mcpForm.fetch_proxy_id" class="input text-xs">
                    <option :value="null">直连（海外/香港服务器推荐）</option>
                    <option v-for="p in proxies" :key="p.id" :value="p.id">
                      {{ p.name }} ({{ p.protocol }}://{{ p.host }}:{{ p.port }})
                    </option>
                  </select>
                </label>

                <label class="space-y-1.5">
                  <span class="input-label mb-0">权限不足响应模式</span>
                  <select v-model="mcpForm.scope_challenge" class="input text-xs">
                    <option value="http">HTTP 403 + WWW-Authenticate（标准推荐）</option>
                    <option value="tool">工具返回 isError + _meta 提示（兼容部分客户端）</option>
                  </select>
                </label>
              </div>

              <div class="space-y-3 rounded-2xl border border-gray-200 p-4 dark:border-dark-700">
                <div class="flex flex-wrap items-center justify-between gap-2">
                  <div>
                    <div class="text-sm font-semibold text-gray-900 dark:text-white">允许的 OAuth 客户端白名单</div>
                    <p class="text-xs text-gray-500 dark:text-dark-400">
                      仅白名单中的客户端及精确匹配的回调地址允许发起授权，支持「预注册客户端」与「CIMD 元数据 URL」两种方式。
                    </p>
                  </div>
                  <div class="flex flex-wrap gap-1.5">
                    <button type="button" class="btn btn-secondary btn-sm text-xs" @click="applyMcpPreset('muse')">+ 预填 Meta Muse</button>
                    <button type="button" class="btn btn-secondary btn-sm text-xs" @click="applyMcpPreset('claude')">+ 预填 Claude Duet</button>
                    <button type="button" class="btn btn-secondary btn-sm text-xs" @click="applyMcpPreset('grok')">+ 预填 Grok Bot</button>
                    <button type="button" class="btn btn-secondary btn-sm text-xs" @click="applyMcpPreset('chatgpt')">+ CIMD (ChatGPT)</button>
                  </div>
                </div>

                <div class="grid gap-3 rounded-xl bg-gray-50/80 p-3 dark:bg-dark-800/50 md:grid-cols-2">
                  <label class="space-y-1">
                    <span class="text-xs font-medium text-gray-600 dark:text-dark-300">客户端类型</span>
                    <select v-model="newMcpClient.type" class="input text-xs">
                      <option value="static">预注册客户端（自定义 Client ID，适配 Muse / Claude / Grok）</option>
                      <option value="cimd">元数据文档 CIMD（Client ID 为 HTTPS JSON URL，适配 ChatGPT）</option>
                    </select>
                  </label>
                  <label class="space-y-1">
                    <span class="text-xs font-medium text-gray-600 dark:text-dark-300">显示名称</span>
                    <input v-model.trim="newMcpClient.name" class="input text-xs" type="text" placeholder="例如：Meta Muse" />
                  </label>
                  <label class="space-y-1 md:col-span-2">
                    <span class="text-xs font-medium text-gray-600 dark:text-dark-300">
                      {{ newMcpClient.type === 'cimd' ? '客户端元数据 URL（Client ID）' : 'Client ID（自定义后填回助手页面）' }}
                    </span>
                    <div class="flex gap-2">
                      <input
                        v-model.trim="newMcpClient.client_id"
                        class="input flex-1 font-mono text-xs"
                        type="text"
                        :placeholder="newMcpClient.type === 'cimd' ? 'https://chatgpt.com/...' : '例如：meta-muse'"
                      />
                      <button
                        v-if="newMcpClient.type === 'cimd'"
                        type="button"
                        class="btn btn-secondary btn-sm shrink-0"
                        :disabled="inspectingCimd"
                        @click="handleInspectCimd"
                      >
                        {{ inspectingCimd ? '读取中...' : '读取元数据' }}
                      </button>
                    </div>
                  </label>
                  <label v-if="newMcpClient.type === 'static'" class="space-y-1 md:col-span-2">
                    <span class="text-xs font-medium text-gray-600 dark:text-dark-300">Client Secret（可选，公共 PKCE 客户端留空即可）</span>
                    <input v-model.trim="newMcpClient.client_secret" class="input font-mono text-xs" type="password" placeholder="仅当助手要求填写 Client Secret 时设置" />
                  </label>
                  <label class="space-y-1 md:col-span-2">
                    <span class="text-xs font-medium text-gray-600 dark:text-dark-300">允许的回调地址（每行一个，须与助手页面显示完全一致）</span>
                    <textarea
                      v-model="newMcpClient.redirect_uris_text"
                      class="input min-h-20 font-mono text-xs"
                      placeholder="https://example.com/oauth/callback"
                    ></textarea>
                  </label>
                  <div v-if="cimdInspectProblems.length" class="rounded-lg bg-amber-50 p-2 text-xs text-amber-800 dark:bg-amber-900/20 dark:text-amber-300 md:col-span-2">
                    元数据提示：{{ cimdInspectProblems.join('；') }}
                  </div>
                  <div class="md:col-span-2">
                    <button type="button" class="btn btn-secondary btn-sm" @click="addMcpClientToList">
                      加入白名单列表
                    </button>
                  </div>
                </div>

                <div class="space-y-2">
                  <div
                    v-for="(client, idx) in mcpForm.clients"
                    :key="client.client_id"
                    class="flex flex-wrap items-start justify-between gap-3 rounded-xl border border-gray-200 px-3 py-2.5 text-xs dark:border-dark-700"
                  >
                    <div class="min-w-0 flex-1 space-y-1">
                      <div class="flex flex-wrap items-center gap-2">
                        <span class="font-semibold text-gray-900 dark:text-white">{{ client.name || client.client_id }}</span>
                        <span class="rounded-full bg-gray-100 px-2 py-0.5 text-[10px] uppercase text-gray-600 dark:bg-dark-700 dark:text-dark-300">
                          {{ client.type }}
                        </span>
                        <span v-if="client.has_client_secret || client.client_secret" class="rounded-full bg-emerald-50 px-2 py-0.5 text-[10px] text-emerald-700 dark:bg-emerald-900/20 dark:text-emerald-300">
                          含 Secret
                        </span>
                      </div>
                      <div class="break-all font-mono text-[11px] text-gray-500 dark:text-dark-400">
                        ID: {{ client.client_id }}
                      </div>
                      <div class="break-all font-mono text-[11px] text-gray-500 dark:text-dark-400">
                        回调: {{ client.redirect_uris.join(' , ') }}
                      </div>
                    </div>
                    <button type="button" class="btn btn-danger btn-sm shrink-0" @click="mcpForm.clients.splice(idx, 1)">
                      移除
                    </button>
                  </div>
                  <div v-if="!mcpForm.clients.length" class="py-3 text-center text-xs text-gray-500 dark:text-dark-400">
                    尚未添加任何 OAuth 客户端
                  </div>
                </div>
              </div>
            </div>

            <div class="card-footer flex flex-wrap items-center gap-3">
              <button class="btn btn-primary btn-sm px-4 py-2" :disabled="savingMcpOAuth" @click="handleSaveMcpOAuth">
                {{ savingMcpOAuth ? '保存中...' : '保存 MCP OAuth 设置' }}
              </button>
              <span class="text-xs text-gray-500 dark:text-dark-400">
                Access Token 有效期 {{ Math.round(mcpMeta.access_token_ttl_sec / 60) }} 分钟，Refresh Token 每次刷新自动轮换并带重放自动吊销保护。
              </span>
            </div>
          </div>

          <div class="card">
            <div class="card-header flex items-center justify-between gap-2">
              <div>
                <h3 class="text-base font-semibold text-gray-900 dark:text-white">已授权的 AI 助手</h3>
                <p class="mt-0.5 text-xs text-gray-500 dark:text-dark-400">查看每个助手获授的权限、分组范围与最近访问时间，支持一键立即撤销。</p>
              </div>
              <button class="btn btn-secondary btn-sm" @click="loadMcpOAuthData">刷新</button>
            </div>
            <div class="card-body">
              <div class="overflow-x-auto rounded-2xl border border-gray-100 dark:border-dark-700">
                <table class="min-w-full text-left text-xs">
                  <thead class="bg-gray-50 text-gray-500 dark:bg-dark-800 dark:text-dark-400">
                    <tr>
                      <th class="px-3 py-2.5">应用</th>
                      <th class="px-3 py-2.5">权限</th>
                      <th class="px-3 py-2.5">访问范围</th>
                      <th class="px-3 py-2.5">最近使用</th>
                      <th class="px-3 py-2.5">状态 / 操作</th>
                    </tr>
                  </thead>
                  <tbody class="divide-y divide-gray-100 dark:divide-dark-700">
                    <tr v-for="authz in mcpAuthorizations" :key="authz.id">
                      <td class="px-3 py-2.5">
                        <div class="font-medium text-gray-900 dark:text-white">{{ authz.client_name || authz.client_id }}</div>
                        <div class="max-w-[200px] truncate font-mono text-[10px] text-gray-400">{{ authz.client_id }}</div>
                      </td>
                      <td class="px-3 py-2.5">
                        <div class="flex flex-wrap gap-1">
                          <span v-for="s in authz.scopes" :key="s" class="rounded-full bg-sky-50 px-2 py-0.5 font-mono text-[10px] text-sky-700 dark:bg-sky-900/20 dark:text-sky-300">
                            {{ s }}
                          </span>
                        </div>
                      </td>
                      <td class="px-3 py-2.5 text-gray-600 dark:text-dark-300">
                        <span v-if="authz.scope_mode === 'all'">全部邮箱</span>
                        <span v-else-if="authz.scope_mode === 'groups'">分组：{{ authz.allowed_groups.join('、') }}</span>
                        <span v-else>指定 {{ authz.allowed_accounts.length }} 个邮箱</span>
                        <span v-if="authz.include_locked" class="ml-1 text-amber-600">（含锁定组）</span>
                      </td>
                      <td class="px-3 py-2.5 text-gray-500 dark:text-dark-400">{{ authz.last_used_at || authz.created_at }}</td>
                      <td class="px-3 py-2.5">
                        <span v-if="authz.revoked_at" class="rounded-full bg-gray-100 px-2 py-0.5 text-gray-500 dark:bg-dark-700 dark:text-dark-400">
                          已撤销 ({{ authz.revoke_reason || 'user' }})
                        </span>
                        <button v-else class="btn btn-danger btn-sm" @click="handleRevokeMcpAuthz(authz)">
                          撤销授权
                        </button>
                      </td>
                    </tr>
                    <tr v-if="!mcpAuthorizations.length">
                      <td colspan="5" class="px-4 py-6 text-center text-gray-500 dark:text-dark-400">
                        暂无已授权的 AI 助手连接记录
                      </td>
                    </tr>
                  </tbody>
                </table>
              </div>
            </div>
          </div>
        </section>

        <section v-else-if="currentSection === 'security'" class="card">
          <div class="card-header">
            <h2 class="text-lg font-semibold text-gray-900 dark:text-white">安全</h2>
            <p class="mt-1 text-sm text-gray-500 dark:text-dark-400">
              修改后台管理员账号与登录密码。保存后当前会话会自动切换到新账号。
            </p>
          </div>

          <div class="card-body grid gap-5 md:grid-cols-2">
            <label class="space-y-2 md:col-span-2">
              <span class="input-label mb-0">管理员账号</span>
              <input v-model.trim="securityForm.email" class="input" type="email" autocomplete="username" />
            </label>
            <label class="space-y-2">
              <span class="input-label mb-0">当前密码</span>
              <input
                v-model="securityForm.currentPassword"
                class="input"
                type="password"
                autocomplete="current-password"
                placeholder="请输入当前登录密码"
              />
            </label>
            <label class="space-y-2">
              <span class="input-label mb-0">新密码</span>
              <input
                v-model="securityForm.newPassword"
                class="input"
                type="password"
                autocomplete="new-password"
                placeholder="大于 12 位，包含大小写和数字"
              />
            </label>
            <label class="space-y-2">
              <span class="input-label mb-0">确认新密码</span>
              <input
                v-model="securityForm.confirmPassword"
                class="input"
                type="password"
                autocomplete="new-password"
                placeholder="再次输入新密码"
              />
            </label>
          </div>

          <div class="card-footer flex flex-wrap items-center gap-3">
            <button class="btn btn-primary" :disabled="savingSecurity" @click="handleSaveSecurity">
              {{ savingSecurity ? '保存中...' : '保存安全设置' }}
            </button>
            <div class="text-xs text-gray-500 dark:text-dark-400">
              密码必须大于 12 位，并同时包含大写字母、小写字母和数字。
            </div>
          </div>
        </section>

        <section v-else-if="currentSection === 'api'" class="card">
          <div class="card-header flex flex-wrap items-start justify-between gap-3">
            <div>
              <h2 class="text-lg font-semibold text-gray-900 dark:text-white">API Token</h2>
              <p class="mt-1 text-sm text-gray-500 dark:text-dark-400">
                为外部系统创建 API Key。完整密钥只会在创建后显示一次，请立即复制保存。
              </p>
            </div>
            <a
              href="https://github.com/vivibudong/EasyMail/blob/main/API_doc.md"
              target="_blank"
              rel="noopener noreferrer"
              class="btn btn-secondary btn-sm shrink-0"
            >
              查看 API 文档 ↗
            </a>
          </div>

          <div class="card-body space-y-5">
            <div
              v-if="createdApiToken"
              class="rounded-2xl border border-cyan-200 bg-cyan-50 p-4 text-sm text-cyan-800 dark:border-cyan-900/50 dark:bg-cyan-900/20 dark:text-cyan-200"
            >
              <div class="font-semibold">新的 API Key 已生成，只显示一次</div>
              <div class="mt-3 flex gap-2">
                <input class="input font-mono text-xs" :value="createdApiToken" readonly />
                <button class="btn btn-secondary" @click="copyApiToken">复制</button>
              </div>
            </div>

            <div class="grid gap-4 md:grid-cols-[260px_minmax(0,1fr)]">
              <label class="space-y-2">
                <span class="input-label mb-0">Token 名称</span>
                <input v-model.trim="apiTokenForm.name" class="input" type="text" placeholder="例如：外部查码服务" />
              </label>
              <div class="space-y-2">
                <span class="input-label mb-0">权限范围</span>
                <div class="grid gap-2 sm:grid-cols-2 xl:grid-cols-3">
                  <label
                    v-for="scope in availableApiScopes"
                    :key="scope"
                    class="flex items-start gap-2 rounded-xl border border-gray-200 px-3 py-2 text-xs text-gray-700 dark:border-dark-700 dark:text-dark-200"
                  >
                    <input v-model="apiTokenForm.scopes" :value="scope" type="checkbox" />
                    <span>
                      <span class="block font-mono">{{ scope }}</span>
                      <span class="mt-0.5 block text-gray-500 dark:text-dark-400">{{ apiScopeLabels[scope] || 'API 权限' }}</span>
                    </span>
                  </label>
                </div>
              </div>
            </div>

            <button class="btn btn-primary" :disabled="creatingApiToken" @click="handleCreateApiToken">
              {{ creatingApiToken ? '创建中...' : '创建 API Key' }}
            </button>

            <div class="overflow-x-auto rounded-2xl border border-gray-100 dark:border-dark-700">
              <table class="min-w-full text-left text-sm">
                <thead class="bg-gray-50 text-xs text-gray-500 dark:bg-dark-800 dark:text-dark-400">
                  <tr>
                    <th class="px-4 py-3">名称</th>
                    <th class="px-4 py-3">权限</th>
                    <th class="px-4 py-3">状态</th>
                    <th class="px-4 py-3">最后使用</th>
                    <th class="px-4 py-3">操作</th>
                  </tr>
                </thead>
                <tbody class="divide-y divide-gray-100 dark:divide-dark-700">
                  <tr v-for="item in apiTokens" :key="item.id">
                    <td class="px-4 py-3 font-medium text-gray-900 dark:text-white">{{ item.name }}</td>
                    <td class="max-w-md px-4 py-3">
                      <div class="flex flex-wrap gap-1">
                        <span
                          v-for="scope in item.scopes"
                          :key="scope"
                          class="rounded-full bg-gray-100 px-2 py-0.5 font-mono text-[10px] text-gray-600 dark:bg-dark-700 dark:text-dark-300"
                        >
                          {{ scope }}
                        </span>
                      </div>
                    </td>
                    <td class="px-4 py-3">
                      <span
                        class="rounded-full px-2 py-0.5 text-xs"
                        :class="item.enabled ? 'bg-emerald-50 text-emerald-700 dark:bg-emerald-900/20 dark:text-emerald-300' : 'bg-gray-100 text-gray-500 dark:bg-dark-700 dark:text-dark-400'"
                      >
                        {{ item.enabled ? '启用' : '已禁用' }}
                      </span>
                    </td>
                    <td class="px-4 py-3 text-xs text-gray-500 dark:text-dark-400">
                      {{ item.last_used_at || '从未使用' }}
                      <span v-if="item.last_used_ip"> / {{ item.last_used_ip }}</span>
                    </td>
                    <td class="px-4 py-3">
                      <div class="flex items-center gap-2">
                        <button
                          class="btn btn-sm"
                          :class="item.enabled ? 'btn-secondary' : 'btn-primary'"
                          :disabled="togglingApiTokenId === item.id || deletingApiTokenId === item.id"
                          @click="handleToggleApiToken(item)"
                        >
                          {{
                            togglingApiTokenId === item.id
                              ? '处理中...'
                              : item.enabled
                                ? '禁用'
                                : '启用'
                          }}
                        </button>
                        <button
                          class="btn btn-danger btn-sm"
                          :disabled="deletingApiTokenId === item.id || togglingApiTokenId === item.id"
                          @click="handleDeleteApiToken(item)"
                        >
                          {{ deletingApiTokenId === item.id ? '删除中...' : '删除' }}
                        </button>
                      </div>
                    </td>
                  </tr>
                  <tr v-if="!apiTokens.length">
                    <td class="px-4 py-6 text-center text-sm text-gray-500 dark:text-dark-400" colspan="5">
                      暂无 API Token
                    </td>
                  </tr>
                </tbody>
              </table>
            </div>
          </div>
        </section>

        <section v-if="showGlobalSaveFooter" class="card p-5">
          <div class="flex flex-wrap items-center gap-3">
            <button class="btn btn-primary btn-sm px-4 py-2" :disabled="saving" @click="handleSave">
              {{ saving ? '保存中...' : '保存设置' }}
            </button>
            <div class="text-xs text-gray-500 dark:text-dark-400">
              当前页面的配置会一起保存，并包含在 ZIP 完整备份中。
            </div>
          </div>
        </section>
      </div>
    </div>
  </AppLayout>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { updateAdminCredentials } from '@/api/auth'
import {
  createApiToken,
  createProxy,
  deleteApiToken,
  deleteProxy,
  disableApiToken,
  enableApiToken,
  getApiTokens,
  getMcpOAuthAuthorizations,
  getMcpOAuthSettings,
  getNotificationTemplateMeta,
  getProxies,
  getSettings,
  getTokenRefreshHistory,
  getTranslateProviders,
  inspectMcpOAuthClient,
  restoreAccountBackup,
  revokeMcpOAuthAuthorization,
  runAccountBackup,
  runTokenRefresh,
  saveMcpOAuthSettings,
  saveSettings,
  sendTestNotification,
  testProxy,
  testTranslateService,
  updateProxy,
  type ApiTokenItem,
  type NotificationTemplateMeta,
} from '@/api/dashboard'
import AppLayout from '@/components/layout/AppLayout.vue'
import { useAuthStore } from '@/stores/auth'
import { useToastStore } from '@/stores/toast'
import type {
  AppSettings,
  McpOAuthAuthorization,
  McpOAuthClient,
  ProxyItem,
  TranslateProviderOption,
} from '@/types'

const route = useRoute()
const router = useRouter()
const sectionGroups = [
  {
    title: '邮箱与收件',
    items: [
      { key: 'auto_receive', label: '自动收件' },
      { key: 'refresh', label: '邮箱刷新' },
      { key: 'proxies', label: '代理配置' },
      { key: 'import', label: '导入规则' },
      { key: 'reading', label: '阅读偏好' },
    ],
  },
  {
    title: '通知与翻译',
    items: [
      { key: 'translate', label: '翻译配置' },
      { key: 'notifications', label: '通知' },
      { key: 'oauth', label: '微软授权' },
    ],
  },
  {
    title: '系统与安全',
    items: [
      { key: 'mcp', label: 'MCP 与 OAuth' },
      { key: 'backup', label: '备份' },
      { key: 'security', label: '安全' },
      { key: 'api', label: 'API' },
    ],
  },
]

const sections = sectionGroups.flatMap((group) => group.items)
const showGlobalSaveFooter = computed(() => !['security', 'api', 'mcp'].includes(currentSection.value))

const defaultTranslateProviders: TranslateProviderOption[] = [
  {
    id: 'free',
    label: '免费聚合翻译（默认：Google POST + 备用源自动降级）',
    requires_api_key: false,
    default_model: '',
    models: [],
    docs_url: '',
    description: '免密钥开箱即用，自动分段并通过 POST 请求 Google 翻译，失败时自动降级到备用通道与 MyMemory。',
  },
  {
    id: 'deepl_free',
    label: 'DeepL API Free（免费版每月 50 万字符）',
    requires_api_key: true,
    default_model: '',
    models: [],
    docs_url: 'https://www.deepl.com/zh/pro-api',
    description: '高质量神经机器翻译，请填写 DeepL API Free 密钥（通常以 :fx 结尾）。',
  },
  {
    id: 'deepl_pro',
    label: 'DeepL API Pro（付费专业版）',
    requires_api_key: true,
    default_model: '',
    models: [],
    docs_url: 'https://www.deepl.com/zh/pro-api',
    description: '使用 DeepL API Pro 正式密钥进行翻译。',
  },
  {
    id: 'deepseek',
    label: 'DeepSeek 官方 API（中文自然、性价比高）',
    requires_api_key: true,
    default_model: 'deepseek-chat',
    models: ['deepseek-chat'],
    docs_url: 'https://platform.deepseek.com/api_keys',
    description: '使用 DeepSeek 官方 API 进行邮件翻译，国内与海外服务器均可稳定访问。',
  },
  {
    id: 'openai',
    label: 'OpenAI 官方 API',
    requires_api_key: true,
    default_model: 'gpt-4o-mini',
    models: ['gpt-4o-mini', 'gpt-4.1-mini', 'gpt-4o'],
    docs_url: 'https://platform.openai.com/api-keys',
    description: '使用 OpenAI 官方模型翻译长邮件，语义流畅自然。',
  },
  {
    id: 'siliconflow',
    label: '硅基流动 SiliconFlow',
    requires_api_key: true,
    default_model: 'Qwen/Qwen2.5-7B-Instruct',
    models: ['Qwen/Qwen2.5-7B-Instruct', 'deepseek-ai/DeepSeek-V3'],
    docs_url: 'https://cloud.siliconflow.cn/account/ak',
    description: '使用硅基流动官方 API，支持 Qwen / DeepSeek 等开源模型。',
  },
  {
    id: 'google_cloud',
    label: 'Google Cloud Translation API v2',
    requires_api_key: true,
    default_model: '',
    models: [],
    docs_url: 'https://cloud.google.com/translate/docs/setup',
    description: '使用 Google Cloud 官方 Translation v2 API Key。',
  },
]

const translateApiDocLinks = [
  {
    label: 'DeepL API（Free / Pro）',
    note: '免费版每月 50 万字符额度',
    url: 'https://www.deepl.com/zh/pro-api',
  },
  {
    label: 'DeepSeek 开放平台',
    note: '申请 API Key，中文翻译性价比高',
    url: 'https://platform.deepseek.com/api_keys',
  },
  {
    label: 'OpenAI Platform',
    note: '申请 OpenAI API Key（支持 GPT-4o mini）',
    url: 'https://platform.openai.com/api-keys',
  },
  {
    label: '硅基流动 SiliconFlow',
    note: '申请 API Key，支持 Qwen / DeepSeek 模型',
    url: 'https://cloud.siliconflow.cn/account/ak',
  },
  {
    label: 'Google Cloud Translation',
    note: 'Google 官方 Cloud Translation API 文档',
    url: 'https://cloud.google.com/translate/docs/setup',
  },
]

const form = reactive<AppSettings>({
  auto_receive_interval: 120,
  import_delimiters: ['---', '||', '|', ',', ';', '\\t'],
  txt_comment_prefix: '#',
  txt_skip_first_line: false,
  startup_auto_login: true,
  mail_list_limit: 0,
  mark_read_on_open: true,
  custom_groups: [],
  custom_tags: [],
  auto_receive_enabled: false,
  auto_receive_interval_minutes: 30,
  auto_receive_group_intervals: {},
  auto_receive_pause_failed: true,
  auto_receive_incremental: true,
  token_refresh_enabled: false,
  token_refresh_interval_minutes: 360,
  token_refresh_mode: 'expiry',
  token_refresh_window_days: 7,
  token_refresh_include_unknown_expiry: true,
  backup_enabled: false,
  backup_interval_minutes: 1440,
  backup_directory: 'backups',
  backup_keep_count: 10,
  backup_include_plaintext: false,
  oauth_client_id: '',
  oauth_redirect_uri: 'http://localhost:8765/callback',
  telegram_enabled: false,
  telegram_bot_token: '',
  telegram_has_bot_token: false,
  telegram_bot_token_masked: '',
  clear_telegram_bot_token: false,
  telegram_chat_id: '',
  telegram_mail_mode: 'hourly',
  telegram_mail_group: '__all__',
  telegram_mail_groups: [],
  telegram_mail_summary_minutes: 60,
  telegram_notify_backup: false,
  telegram_parse_mode: 'HTML',
  telegram_instant_template: '',
  telegram_summary_header_template: '',
  telegram_summary_item_template: '',
  telegram_interactive_enabled: true,
  telegram_buttons: ['body', 'translate', 'attachments', 'star', 'mark_read', 'delete'],
  telegram_body_max_chars: 1800,
  telegram_translate_subject: true,
  translate_provider: 'free',
  translate_api_key: '',
  translate_has_api_key: false,
  translate_api_key_masked: '',
  clear_translate_api_key: false,
  translate_model: '',
  translate_fallback_to_free: true,
  group_proxy_ids: {},
})

// ---- Proxies State ----
const proxies = ref<ProxyItem[]>([])
const savingProxy = ref(false)
const testingProxyId = ref<number | null>(null)
const editingProxyId = ref<number | null>(null)
const proxyForm = reactive({
  name: '',
  protocol: 'socks5' as 'http' | 'https' | 'socks5' | 'socks4',
  host: '',
  port: 1080,
  username: '',
  password: '',
})
const proxyGroupNames = computed(() => ['未分组', ...(form.custom_groups || []).map((g) => g.name)])

// ---- MCP & OAuth 2.1 State ----
const savingMcpOAuth = ref(false)
const inspectingCimd = ref(false)
const cimdInspectProblems = ref<string[]>([])
const mcpAuthorizations = ref<McpOAuthAuthorization[]>([])
const mcpMeta = reactive({
  access_token_ttl_sec: 900,
  refresh_token_ttl_sec: 2592000,
})
const mcpForm = reactive<{
  enabled: boolean
  public_url: string
  fetch_proxy_id: number | null
  scope_challenge: 'http' | 'tool'
  clients: McpOAuthClient[]
}>({
  enabled: false,
  public_url: '',
  fetch_proxy_id: null,
  scope_challenge: 'http',
  clients: [],
})
const newMcpClient = reactive({
  type: 'static' as 'static' | 'cimd',
  name: '',
  client_id: '',
  client_secret: '',
  redirect_uris_text: '',
})
const effectiveMcpEndpoint = computed(() => {
  const base = (mcpForm.public_url || window.location.origin).replace(/\/+$/, '')
  return `${base}/mcp`
})

const saving = ref(false)
const savingSecurity = ref(false)
const testingNotification = ref(false)
const instantTemplateInput = ref<HTMLTextAreaElement | null>(null)
const notificationMeta = ref<NotificationTemplateMeta>({
  default_instant_template:
    '<b>📬 收到一封新邮件</b>\n━━━━━━━━━━━━━━\n<b>📁 分组：</b>{group}\n<b>📮 邮箱：</b><code>{email}</code>\n<b>📝 主题：</b>{subject}\n<b>📨 发件人：</b>{sender_email}\n<b>🕒 时间：</b>{date}\n{codes_line}\n{has_attachments}',
  default_summary_header_template:
    '<b>📬 收到 {count} 封新邮件</b>\n━━━━━━━━━━━━━━\n<b>📁 监听分组：</b>{groups}\n\n{items}\n{remaining}',
  default_summary_item_template: '• <code>{email}</code> | <b>{subject}</b>\n  发件人：{sender_email} {codes}',
  variables: [
    { key: '{group}', label: '分组', example: '重要账号' },
    { key: '{email}', label: '收件邮箱', example: 'user@outlook.com' },
    { key: '{folder}', label: '文件夹', example: '收件箱' },
    { key: '{subject}', label: '邮件主题', example: '您的验证码是 482910（Your verification code is 482910）' },
    { key: '{subject_raw}', label: '原始主题', example: 'Your verification code is 482910' },
    { key: '{sender}', label: '发件人全称', example: 'GitHub <noreply@github.com>' },
    { key: '{sender_email}', label: '发件人邮箱', example: 'noreply@github.com' },
    { key: '{date}', label: '邮件时间', example: '2026-11-27 09:30:00' },
    { key: '{codes}', label: '验证码', example: '482910' },
    { key: '{codes_line}', label: '智能验证码行', example: '🔑 验证码：482910' },
    { key: '{preview}', label: '正文摘要', example: 'Hi, your one-time verification code is 482910...' },
    { key: '{has_attachments}', label: '附件标识', example: '📎 包含附件' },
    { key: '{note}', label: '账号备注', example: '主号 / 美区' },
    { key: '{tags}', label: '账号标签', example: 'VIP、常用' },
  ],
  summary_variables: [
    { key: '{count}', label: '本次新邮件数', example: '3' },
    { key: '{groups}', label: '监听分组', example: '全部邮箱' },
    { key: '{items}', label: '邮件列表块', example: '(按单条模板渲染)' },
    { key: '{remaining}', label: '剩余待发提示', example: '… 其余 2 封将继续在下一条发送' },
  ],
  button_options: [
    { id: 'body', label: '查看正文', description: '点击直接在 TG 中拉取并展开邮件纯文本正文（支持收起）' },
    { id: 'translate', label: '翻译正文', description: '调用后台配置的翻译引擎将正文翻译为中文（支持原文切换）' },
    { id: 'attachments', label: '获取附件', description: '当邮件包含附件时显示，点击直接发送文件/ZIP 到 TG' },
    { id: 'star', label: '标星/取消标星', description: '一键切换邮件星标状态并同步到 Web 端' },
    { id: 'mark_read', label: '标记已读', description: '一键将邮件标为已读并同步远程邮箱' },
    { id: 'delete', label: '删除邮件', description: '带二次确认按钮，确认后同步删除远程与本地邮件' },
  ],
})
const testingTranslation = ref(false)
const translateTestResult = ref('')
const showTranslateApiKey = ref(false)
const translateProviders = ref<TranslateProviderOption[]>(defaultTranslateProviders)
const runningTokenRefresh = ref(false)
const runningBackup = ref(false)
const newDelimiter = ref('')
const toastStore = useToastStore()
const authStore = useAuthStore()
const restoreBackupInput = ref<HTMLInputElement | null>(null)
const tokenRefreshHistory = ref<
  Array<{
    id: number
    created_at: string
    trigger_source: string
    payload: Record<string, any>
  }>
>([])
const apiTokens = ref<ApiTokenItem[]>([])
const availableApiScopes = ref<string[]>([])
const createdApiToken = ref('')
const creatingApiToken = ref(false)
const togglingApiTokenId = ref('')
const deletingApiTokenId = ref('')
const apiTokenForm = reactive({
  name: '',
  scopes: ['read:accounts', 'read:mails'],
})
const apiScopeLabels: Record<string, string> = {
  'read:accounts': '查询邮箱、分组、标签、队列、版本',
  'read:mails': '查询邮件、详情和验证码',
  'write:accounts': '导入账号',
  'write:taxonomy': '管理分组、标签和旗标',
  'task:receive': '执行收件任务',
  'task:login': '执行重新登录任务',
  'task:backup': '执行备份',
  'notify:send': '发送手动通知',
  'read:logs': '查询日志',
  'admin:tokens': '预留管理权限',
}

const currentSection = computed(() => {
  const section = String(route.query.section || 'import')
  return sections.some((item) => item.key === section) ? section : 'import'
})

const groupOptions = computed(() => ['未分组', ...form.custom_groups.map((item) => item.name).filter((name) => name)])
const autoReceiveGroupRows = computed(() => [
  { name: '未分组', color: '#D6EAF8', locked: false },
  ...form.custom_groups.map((item) => ({
    name: item.name,
    color: item.color || '#D6EAF8',
    locked: Boolean(item.locked),
  })),
])
const notificationGroupOptions = computed(() => [
  { value: '__all__', label: '全部邮箱' },
  ...groupOptions.value.map((group) => ({ value: group, label: group })),
])
const selectedTranslateProvider = computed(
  () => translateProviders.value.find((item) => item.id === form.translate_provider) || translateProviders.value[0],
)

watch(
  () => form.translate_provider,
  () => {
    const provider = selectedTranslateProvider.value
    if (!provider || !provider.models.length) {
      form.translate_model = ''
      return
    }
    if (!provider.models.includes(form.translate_model)) {
      form.translate_model = provider.default_model || provider.models[0] || ''
    }
  },
)

const securityForm = reactive({
  email: '',
  currentPassword: '',
  newPassword: '',
  confirmPassword: '',
})

onMounted(async () => {
  const response = await getSettings()
  Object.assign(form, response.data)
  form.clear_telegram_bot_token = false
  form.clear_translate_api_key = false
  securityForm.email = authStore.user?.email || ''
  await Promise.all([
    loadTranslateProviders(),
    loadNotificationTemplateMeta(),
    loadTokenRefreshHistory(),
    loadApiTokens(),
    loadProxies(),
    loadMcpOAuthData(),
  ])
})

watch(
  () => route.query.section,
  (value) => {
    const section = String(value || 'import')
    if (!sections.some((item) => item.key === section)) {
      router.replace({ query: { ...route.query, section: 'import' } })
    }
  },
  { immediate: true },
)

function switchSection(section: string) {
  router.replace({ query: { ...route.query, section } })
}

function addDelimiter() {
  const raw = newDelimiter.value.trim()
  if (!raw) return
  const value = raw.toUpperCase() === 'TAB' ? '\\t' : raw
  if (!form.import_delimiters.includes(value)) {
    form.import_delimiters.push(value)
  }
  newDelimiter.value = ''
}

function removeDelimiter(index: number) {
  form.import_delimiters.splice(index, 1)
}

async function handleSave() {
  saving.value = true
  try {
    const response = await saveSettings(form)
    Object.assign(form, response.data)
    form.clear_telegram_bot_token = false
    form.clear_translate_api_key = false
    toastStore.push(response.message, 'success')
  } catch (error: any) {
    toastStore.push(error?.response?.data?.detail || '设置保存失败', 'error')
  } finally {
    saving.value = false
  }
}

function validateSecurityForm() {
  const email = securityForm.email.trim().toLowerCase()
  if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email)) {
    toastStore.push('管理员账号必须为邮箱格式', 'error')
    return null
  }
  if (!securityForm.currentPassword) {
    toastStore.push('请输入当前密码', 'error')
    return null
  }
  if (securityForm.newPassword.length <= 12) {
    toastStore.push('新密码长度必须大于 12 位', 'error')
    return null
  }
  if (!/[a-z]/.test(securityForm.newPassword)) {
    toastStore.push('新密码必须包含小写字母', 'error')
    return null
  }
  if (!/[A-Z]/.test(securityForm.newPassword)) {
    toastStore.push('新密码必须包含大写字母', 'error')
    return null
  }
  if (!/\d/.test(securityForm.newPassword)) {
    toastStore.push('新密码必须包含数字', 'error')
    return null
  }
  if (securityForm.newPassword !== securityForm.confirmPassword) {
    toastStore.push('两次输入的新密码不一致', 'error')
    return null
  }
  return email
}

async function handleSaveSecurity() {
  const email = validateSecurityForm()
  if (!email) return
  savingSecurity.value = true
  try {
    const response = await updateAdminCredentials({
      email,
      current_password: securityForm.currentPassword,
      new_password: securityForm.newPassword,
    })
    authStore.setSession(response.data.token || '', response.data.user)
    securityForm.email = response.data.user.email
    securityForm.currentPassword = ''
    securityForm.newPassword = ''
    securityForm.confirmPassword = ''
    toastStore.push(response.message, 'success')
  } catch (error: any) {
    toastStore.push(error?.response?.data?.detail || '安全设置保存失败', 'error')
  } finally {
    savingSecurity.value = false
  }
}

async function loadApiTokens() {
  try {
    const response = await getApiTokens()
    apiTokens.value = response.data.items
    availableApiScopes.value = response.data.available_scopes.filter((scope) => scope !== 'admin:tokens')
  } catch (error: any) {
    toastStore.push(error?.response?.data?.detail || '加载 API Token 失败', 'error')
  }
}

async function handleCreateApiToken() {
  if (!apiTokenForm.name.trim()) {
    toastStore.push('请输入 Token 名称', 'error')
    return
  }
  if (!apiTokenForm.scopes.length) {
    toastStore.push('请至少选择一个权限', 'error')
    return
  }
  creatingApiToken.value = true
  try {
    const response = await createApiToken({
      name: apiTokenForm.name.trim(),
      scopes: apiTokenForm.scopes,
    })
    createdApiToken.value = response.data.token
    apiTokenForm.name = ''
    apiTokenForm.scopes = ['read:accounts', 'read:mails']
    await loadApiTokens()
    toastStore.push(response.message, 'success')
  } catch (error: any) {
    toastStore.push(error?.response?.data?.detail || '创建 API Key 失败', 'error')
  } finally {
    creatingApiToken.value = false
  }
}

function normalizeDefaultReceiveInterval() {
  const val = Number(form.auto_receive_interval_minutes)
  if (!Number.isFinite(val) || val <= 0) {
    form.auto_receive_interval_minutes = 0
  } else if (val < 30) {
    form.auto_receive_interval_minutes = 30
  } else {
    form.auto_receive_interval_minutes = Math.round(val)
  }
}

function getGroupReceiveIntervalInput(groupName: string) {
  const map = form.auto_receive_group_intervals || {}
  if (Object.prototype.hasOwnProperty.call(map, groupName)) {
    return String(map[groupName])
  }
  return ''
}

function onGroupReceiveIntervalInput(groupName: string, raw: string) {
  const trimmed = raw.trim()
  if (!form.auto_receive_group_intervals) {
    form.auto_receive_group_intervals = {}
  }
  if (trimmed === '') {
    delete form.auto_receive_group_intervals[groupName]
    return
  }
  const num = Number(trimmed)
  if (Number.isFinite(num)) {
    form.auto_receive_group_intervals[groupName] = Math.max(0, Math.round(num))
  }
}

function normalizeGroupReceiveInterval(groupName: string) {
  const map = form.auto_receive_group_intervals || {}
  if (!Object.prototype.hasOwnProperty.call(map, groupName)) return
  const val = Number(map[groupName])
  if (!Number.isFinite(val) || val <= 0) {
    map[groupName] = 0
  } else if (val < 1) {
    map[groupName] = 1
  } else if (val > 10080) {
    map[groupName] = 10080
  } else {
    map[groupName] = Math.round(val)
  }
}

function describeGroupReceivePolicy(groupName: string) {
  const map = form.auto_receive_group_intervals || {}
  const hasCustom = Object.prototype.hasOwnProperty.call(map, groupName)
  const effective = hasCustom ? Number(map[groupName]) : Number(form.auto_receive_interval_minutes)
  if (!Number.isFinite(effective) || effective <= 0) {
    return hasCustom ? '永不自动收件（仅手动）' : '跟随默认（永不自动收件）'
  }
  if (hasCustom) {
    const safeVal = Math.max(1, Math.min(10080, Math.round(effective)))
    return safeVal < 10 ? `每 ${safeVal} 分钟自动收件（高频 Delta 增量）` : `每 ${safeVal} 分钟自动收件`
  }
  const safeVal = Math.max(30, Math.min(10080, Math.round(effective)))
  return `跟随默认（每 ${safeVal} 分钟）`
}

async function handleToggleApiToken(item: ApiTokenItem) {
  togglingApiTokenId.value = item.id
  try {
    const response = item.enabled ? await disableApiToken(item.id) : await enableApiToken(item.id)
    toastStore.push(response.message, 'success')
    await loadApiTokens()
  } catch (error: any) {
    toastStore.push(error?.response?.data?.detail || (item.enabled ? '禁用 API Token 失败' : '启用 API Token 失败'), 'error')
  } finally {
    togglingApiTokenId.value = ''
  }
}

async function handleDeleteApiToken(item: ApiTokenItem) {
  if (!window.confirm(`确定永久删除 API Token「${item.name}」吗？删除后无法恢复。`)) {
    return
  }
  deletingApiTokenId.value = item.id
  try {
    const response = await deleteApiToken(item.id)
    toastStore.push(response.message, 'success')
    await loadApiTokens()
  } catch (error: any) {
    toastStore.push(error?.response?.data?.detail || '删除 API Token 失败', 'error')
  } finally {
    deletingApiTokenId.value = ''
  }
}

async function copyApiToken() {
  if (!createdApiToken.value) return
  await navigator.clipboard.writeText(createdApiToken.value)
  toastStore.push('API Key 已复制', 'success')
}

async function copyText(text: string, msg: string) {
  try {
    await navigator.clipboard.writeText(text)
    toastStore.push(msg, 'success')
  } catch {
    toastStore.push('复制失败，请手动选中复制', 'error')
  }
}

// ---- Proxies Handlers ----
async function loadProxies() {
  try {
    const response = await getProxies()
    proxies.value = response.data.items || []
  } catch {
    // Ignore initial proxy load errors
  }
}

function resetProxyForm() {
  editingProxyId.value = null
  proxyForm.name = ''
  proxyForm.protocol = 'socks5'
  proxyForm.host = ''
  proxyForm.port = 1080
  proxyForm.username = ''
  proxyForm.password = ''
}

function startEditProxy(item: ProxyItem) {
  editingProxyId.value = item.id
  proxyForm.name = item.name
  proxyForm.protocol = item.protocol
  proxyForm.host = item.host
  proxyForm.port = item.port
  proxyForm.username = item.username
  proxyForm.password = ''
}

async function handleSaveProxy() {
  if (!proxyForm.name.trim() || !proxyForm.host.trim()) {
    toastStore.push('请填写代理名称和主机地址', 'error')
    return
  }
  savingProxy.value = true
  try {
    if (editingProxyId.value) {
      const res = await updateProxy(editingProxyId.value, {
        name: proxyForm.name,
        protocol: proxyForm.protocol,
        host: proxyForm.host,
        port: proxyForm.port,
        username: proxyForm.username,
        password: proxyForm.password || undefined,
      })
      toastStore.push(res.message, 'success')
    } else {
      const res = await createProxy({
        name: proxyForm.name,
        protocol: proxyForm.protocol,
        host: proxyForm.host,
        port: proxyForm.port,
        username: proxyForm.username,
        password: proxyForm.password,
      })
      toastStore.push(res.message, 'success')
    }
    resetProxyForm()
    await loadProxies()
  } catch (error: any) {
    toastStore.push(error?.response?.data?.detail || '保存代理失败', 'error')
  } finally {
    savingProxy.value = false
  }
}

async function handleDeleteProxy(item: ProxyItem) {
  if (!window.confirm(`确定删除代理「${item.name}」吗？关联账号将恢复直连。`)) return
  try {
    const res = await deleteProxy(item.id)
    toastStore.push(res.message, 'success')
    if (editingProxyId.value === item.id) resetProxyForm()
    await loadProxies()
  } catch (error: any) {
    toastStore.push(error?.response?.data?.detail || '删除代理失败', 'error')
  }
}

async function handleTestProxy(item: ProxyItem) {
  testingProxyId.value = item.id
  try {
    const res = await testProxy(item.id, 'imap-mail.outlook.com:993')
    toastStore.push(res.message, 'success')
  } catch (error: any) {
    toastStore.push(error?.response?.data?.detail || '代理测试失败', 'error')
  } finally {
    testingProxyId.value = null
  }
}

function onGroupProxyChange(groupName: string, rawVal: string) {
  if (!form.group_proxy_ids) {
    form.group_proxy_ids = {}
  }
  const num = Number(rawVal)
  if (!rawVal || !Number.isFinite(num) || num <= 0) {
    delete form.group_proxy_ids[groupName]
  } else {
    form.group_proxy_ids[groupName] = Math.round(num)
  }
}

// ---- MCP & OAuth 2.1 Handlers ----
async function loadMcpOAuthData() {
  try {
    const [settingsRes, authzRes] = await Promise.all([
      getMcpOAuthSettings(),
      getMcpOAuthAuthorizations(),
    ])
    const s = settingsRes.data
    mcpForm.enabled = Boolean(s.enabled)
    mcpForm.public_url = s.public_url || (window.location.protocol === 'https:' ? window.location.origin : '')
    mcpForm.fetch_proxy_id = s.fetch_proxy_id ?? null
    mcpForm.scope_challenge = s.scope_challenge === 'tool' ? 'tool' : 'http'
    mcpForm.clients = (s.clients || []).map((c) => ({ ...c, redirect_uris: [...(c.redirect_uris || [])] }))
    mcpMeta.access_token_ttl_sec = s.access_token_ttl_sec || 900
    mcpMeta.refresh_token_ttl_sec = s.refresh_token_ttl_sec || 2592000
    mcpAuthorizations.value = authzRes.data.items || []
  } catch {
    // Ignore initial load failure
  }
}

function applyMcpPreset(preset: 'muse' | 'claude' | 'grok' | 'chatgpt') {
  cimdInspectProblems.value = []
  if (preset === 'muse') {
    newMcpClient.type = 'static'
    newMcpClient.name = 'Meta Muse'
    newMcpClient.client_id = 'meta-muse'
    newMcpClient.client_secret = ''
    newMcpClient.redirect_uris_text = ''
    toastStore.push('已预填 Meta Muse 模板，请粘贴 Muse 页面显示的回调地址（Redirect URI）后加入白名单', 'success')
  } else if (preset === 'claude') {
    newMcpClient.type = 'static'
    newMcpClient.name = 'Claude Duet'
    newMcpClient.client_id = 'claude-duet'
    newMcpClient.client_secret = ''
    newMcpClient.redirect_uris_text = 'https://claude.ai/api/mcp/auth_callback'
  } else if (preset === 'grok') {
    newMcpClient.type = 'static'
    newMcpClient.name = 'Grok Bot'
    newMcpClient.client_id = 'grok-bot'
    newMcpClient.client_secret = ''
    newMcpClient.redirect_uris_text = ''
    toastStore.push('已预填 Grok Bot 模板，请粘贴 Grok 页面显示的回调地址后加入白名单', 'success')
  } else {
    newMcpClient.type = 'cimd'
    newMcpClient.name = 'ChatGPT'
    newMcpClient.client_id = ''
    newMcpClient.client_secret = ''
    newMcpClient.redirect_uris_text = ''
    toastStore.push('请粘贴 ChatGPT 提供的客户端元数据 URL 并点击「读取元数据」', 'success')
  }
}

async function handleInspectCimd() {
  if (!newMcpClient.client_id.trim()) {
    toastStore.push('请先填写客户端元数据 URL', 'error')
    return
  }
  inspectingCimd.value = true
  cimdInspectProblems.value = []
  try {
    const res = await inspectMcpOAuthClient(newMcpClient.client_id.trim(), mcpForm.fetch_proxy_id)
    if (res.data.client_name && !newMcpClient.name) {
      newMcpClient.name = res.data.client_name
    }
    if (res.data.redirect_uris.length) {
      newMcpClient.redirect_uris_text = res.data.redirect_uris.join('\n')
    }
    cimdInspectProblems.value = res.data.problems || []
    toastStore.push(res.message, 'success')
  } catch (error: any) {
    toastStore.push(error?.response?.data?.detail || '读取元数据失败', 'error')
  } finally {
    inspectingCimd.value = false
  }
}

function addMcpClientToList() {
  const cid = newMcpClient.client_id.trim()
  const redirects = newMcpClient.redirect_uris_text
    .split(/[\r\n,]+/)
    .map((s) => s.trim())
    .filter(Boolean)
  if (!cid) {
    toastStore.push('请填写 Client ID', 'error')
    return
  }
  if (!redirects.length) {
    toastStore.push('请至少填写一个回调地址（Redirect URI）', 'error')
    return
  }
  const existingIdx = mcpForm.clients.findIndex((c) => c.client_id === cid)
  const item: McpOAuthClient = {
    type: newMcpClient.type,
    client_id: cid,
    name: newMcpClient.name.trim() || cid,
    redirect_uris: redirects,
    ...(newMcpClient.type === 'static' && newMcpClient.client_secret ? { client_secret: newMcpClient.client_secret } : {}),
  }
  if (existingIdx >= 0) {
    mcpForm.clients.splice(existingIdx, 1, item)
  } else {
    mcpForm.clients.push(item)
  }
  newMcpClient.name = ''
  newMcpClient.client_id = ''
  newMcpClient.client_secret = ''
  newMcpClient.redirect_uris_text = ''
  cimdInspectProblems.value = []
  toastStore.push('已加入客户端列表，请点击下方「保存 MCP OAuth 设置」生效', 'success')
}

async function handleSaveMcpOAuth() {
  savingMcpOAuth.value = true
  try {
    const res = await saveMcpOAuthSettings({
      enabled: mcpForm.enabled,
      public_url: mcpForm.public_url,
      fetch_proxy_id: mcpForm.fetch_proxy_id,
      scope_challenge: mcpForm.scope_challenge,
      clients: mcpForm.clients,
    })
    mcpForm.enabled = res.data.enabled
    mcpForm.public_url = res.data.public_url
    mcpForm.clients = res.data.clients || []
    toastStore.push(res.message, 'success')
  } catch (error: any) {
    toastStore.push(error?.response?.data?.detail || '保存 MCP OAuth 设置失败', 'error')
  } finally {
    savingMcpOAuth.value = false
  }
}

async function handleRevokeMcpAuthz(authz: McpOAuthAuthorization) {
  if (!window.confirm(`确定撤销「${authz.client_name || authz.client_id}」的访问授权吗？撤销后该助手将立即失去访问权限。`)) {
    return
  }
  try {
    const res = await revokeMcpOAuthAuthorization(authz.id)
    toastStore.push(res.message, 'success')
    await loadMcpOAuthData()
  } catch (error: any) {
    toastStore.push(error?.response?.data?.detail || '撤销授权失败', 'error')
  }
}

async function loadTranslateProviders() {
  try {
    const response = await getTranslateProviders()
    if (response.data.items.length) {
      translateProviders.value = response.data.items
    }
  } catch {
    // Keep built-in fallback list when request fails.
  }
}

async function handleTestTranslation() {
  testingTranslation.value = true
  translateTestResult.value = ''
  try {
    const response = await testTranslateService({
      provider: form.translate_provider,
      api_key: form.translate_api_key,
      model: form.translate_model,
    })
    translateTestResult.value = `测试成功（${response.data.provider}）：${response.data.translated_text}`
    toastStore.push(response.message, 'success')
  } catch (error: any) {
    toastStore.push(error?.response?.data?.detail || '翻译测试失败', 'error')
  } finally {
    testingTranslation.value = false
  }
}

async function loadNotificationTemplateMeta() {
  try {
    const response = await getNotificationTemplateMeta()
    if (response.data) {
      notificationMeta.value = response.data
    }
  } catch {
    // Keep built-in fallback metadata.
  }
}

function insertTemplateVariable(token: string) {
  const el = instantTemplateInput.value
  const current = form.telegram_instant_template || ''
  if (!el) {
    form.telegram_instant_template = current ? `${current}${token}` : token
    return
  }
  const start = el.selectionStart ?? current.length
  const end = el.selectionEnd ?? current.length
  form.telegram_instant_template = current.slice(0, start) + token + current.slice(end)
  requestAnimationFrame(() => {
    el.focus()
    const nextPos = start + token.length
    el.setSelectionRange(nextPos, nextPos)
  })
}

function resetInstantTemplate() {
  form.telegram_instant_template = notificationMeta.value.default_instant_template
}

function resetSummaryTemplates() {
  form.telegram_summary_header_template = notificationMeta.value.default_summary_header_template
  form.telegram_summary_item_template = notificationMeta.value.default_summary_item_template
}

function escapeHtmlSafe(text: string) {
  return text
    .replaceAll('&', '&amp;')
    .replaceAll('<', '&lt;')
    .replaceAll('>', '&gt;')
    .replaceAll('"', '&quot;')
}

const instantTemplateHtmlWarning = computed(() => {
  if (form.telegram_parse_mode !== 'HTML') return ''
  const tpl = form.telegram_instant_template || ''
  if (!tpl.includes('<')) return ''
  const allowed = new Set(['b', 'strong', 'i', 'em', 'u', 'ins', 's', 'strike', 'del', 'code', 'pre', 'blockquote', 'tg-spoiler', 'a'])
  const stack: string[] = []
  const stray: string[] = []
  const re = /<(\/?)([a-zA-Z][a-zA-Z0-9-]*)(?:\s+[^>]*)?>/g
  let m: RegExpExecArray | null
  while ((m = re.exec(tpl)) !== null) {
    const isClose = Boolean(m[1])
    const tag = m[2].toLowerCase()
    if (!allowed.has(tag)) continue
    if (!isClose) {
      stack.push(tag)
    } else {
      const idx = stack.lastIndexOf(tag)
      if (idx === -1) {
        stray.push(`</${tag}>`)
      } else {
        stack.splice(idx)
      }
    }
  }
  if (!stray.length && !stack.length) return ''
  const parts: string[] = []
  if (stray.length) parts.push(`多余闭合标签 ${stray.join(' ')}`)
  if (stack.length) parts.push(`未闭合标签 ${stack.map((t) => `<${t}>`).join(' ')}`)
  return `检测到 HTML 标签未配对（${parts.join('，')}），推送时会自动修复，建议清理模板中的多余标签。`
})

const renderedNotificationPreviewHtml = computed(() => {
  const mode = form.telegram_parse_mode === 'HTML' ? 'HTML' : 'plain'
  const rawTpl = form.telegram_instant_template.trim() || notificationMeta.value.default_instant_template
  const sampleRawSubject = 'Your verification code is 482910'
  const sampleSubject = form.telegram_translate_subject
    ? `您的验证码是 482910（${sampleRawSubject}）`
    : sampleRawSubject
  const sampleCtx: Record<string, string> = {
    group: '示例分组',
    email: 'demo@outlook.com',
    folder: '收件箱',
    subject: sampleSubject,
    subject_raw: sampleRawSubject,
    sender: 'EasyMail Bot <noreply@easymail.local>',
    sender_email: 'noreply@easymail.local',
    date: '2026-11-27 09:30:00',
    codes: mode === 'HTML' ? '<code>482910</code>' : '482910',
    codes_line: mode === 'HTML' ? '<b>🔑 验证码：</b><code>482910</code>' : '🔑 验证码：482910',
    preview: 'Hello! Your EasyMail verification code is 482910...',
    has_attachments: '📎 包含附件',
    note: '主号 / 美区',
    tags: 'VIP、常用',
  }
  const rendered = rawTpl.replace(/\{([a-zA-Z0-9_]+)\}/g, (match, key) => {
    if (Object.prototype.hasOwnProperty.call(sampleCtx, key)) {
      return mode === 'HTML' && !['codes', 'codes_line'].includes(key)
        ? escapeHtmlSafe(sampleCtx[key])
        : sampleCtx[key]
    }
    return match
  })
  const collapsed = rendered
    .split('\n')
    .map((line) => line.trimEnd())
    .filter((line, idx, arr) => !(line.trim() === '' && (idx === 0 || arr[idx - 1].trim() === '')))
    .join('\n')
    .trim()

  if (mode !== 'HTML') {
    return escapeHtmlSafe(collapsed)
  }
  // Safely render only Telegram-supported basic inline HTML tags in preview
  const safe = escapeHtmlSafe(collapsed)
  return safe
    .replaceAll('&lt;b&gt;', '<strong>')
    .replaceAll('&lt;/b&gt;', '</strong>')
    .replaceAll('&lt;i&gt;', '<em>')
    .replaceAll('&lt;/i&gt;', '</em>')
    .replaceAll('&lt;code&gt;', '<code class="rounded bg-gray-100 px-1 py-0.5 font-mono text-[11px] text-primary-700 dark:bg-dark-700 dark:text-primary-300">')
    .replaceAll('&lt;/code&gt;', '</code>')
})

const previewButtonRows = computed(() => {
  const enabled = new Set(form.telegram_buttons || [])
  const row1: string[] = []
  if (enabled.has('body')) row1.push('📖 查看正文')
  if (enabled.has('translate')) row1.push('🌐 翻译正文')
  if (enabled.has('attachments')) row1.push('📎 获取附件')
  const row2: string[] = []
  if (enabled.has('star')) row2.push('☆ 标星')
  if (enabled.has('mark_read')) row2.push('✅ 标为已读')
  if (enabled.has('delete')) row2.push('🗑️ 删除')
  return [row1, row2].filter((row) => row.length > 0)
})

async function handleTestNotification() {
  testingNotification.value = true
  try {
    const saveResponse = await saveSettings(form)
    Object.assign(form, saveResponse.data)
    form.clear_telegram_bot_token = false
    form.clear_translate_api_key = false
    const response = await sendTestNotification()
    toastStore.push(response.message, 'success')
  } catch (error: any) {
    toastStore.push(error?.response?.data?.detail || '测试通知发送失败', 'error')
  } finally {
    testingNotification.value = false
  }
}

async function loadTokenRefreshHistory() {
  try {
    const response = await getTokenRefreshHistory()
    tokenRefreshHistory.value = response.data.items
  } catch (error: any) {
    toastStore.push(error?.response?.data?.detail || '加载刷新历史失败', 'error')
  }
}

async function handleRunTokenRefresh(onlyExpiring = false) {
  runningTokenRefresh.value = true
  try {
    const response = await runTokenRefresh(onlyExpiring)
    toastStore.push(response.message, 'success')
    await loadTokenRefreshHistory()
  } catch (error: any) {
    toastStore.push(error?.response?.data?.detail || 'Token 刷新失败', 'error')
  } finally {
    runningTokenRefresh.value = false
  }
}

async function handleRunBackup() {
  runningBackup.value = true
  try {
    const response = await runAccountBackup()
    toastStore.push(`${response.message}：${response.data.path}`, 'success')
  } catch (error: any) {
    toastStore.push(error?.response?.data?.detail || '账号备份失败', 'error')
  } finally {
    runningBackup.value = false
  }
}

async function handleRestoreBackupFile(event: Event) {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  input.value = ''
  if (!file) return
  try {
    const response = await restoreAccountBackup(file)
    toastStore.push(
      `${response.message}：恢复 ${response.data.accounts} 个账号，${response.data.custom_groups} 个分组，${response.data.custom_tags} 个标签`,
      'success',
    )
  } catch (error: any) {
    toastStore.push(error?.response?.data?.detail || '恢复备份失败', 'error')
  }
}
</script>
