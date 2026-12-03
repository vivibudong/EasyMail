<template>
  <AppLayout
    title="后台面板"
    :metrics="headerMetrics"
    :non-success-accounts="nonSuccessAccounts"
    :queue-details="queueDetails"
    :show-task-button="false"
    :full-height="true"
    @show-account-detail="handleShowAccountDetail"
  >
    <div class="h-full min-h-0">
      <section class="card flex h-full min-h-0 flex-col overflow-hidden">
        <div class="flex shrink-0 flex-wrap items-center gap-2 border-b border-gray-100 px-3 py-2 dark:border-dark-800">
          <div class="flex items-center gap-1.5">
            <button class="btn btn-primary btn-sm" @click="handleReceiveAll">收取全部</button>
            <button class="btn btn-secondary btn-sm" @click="triggerImport">导入</button>
            <button class="btn btn-secondary btn-sm" @click="handleExportAccounts">导出</button>
          </div>

          <div
            v-if="hasSelection"
            class="flex flex-wrap items-center gap-1.5 rounded-lg border border-primary-200/80 bg-primary-50/60 px-2 py-1 dark:border-primary-800/50 dark:bg-primary-900/15"
          >
            <span class="text-[11px] font-semibold text-primary-700 dark:text-primary-300">
              已选 {{ checkedAccounts.length }}
            </span>
            <button class="btn btn-secondary btn-sm py-0.5 text-[11px]" @click="handleReceiveChecked">
              收件
            </button>
            <button class="btn btn-secondary btn-sm py-0.5 text-[11px]" @click="handleReloginChecked">
              重登
            </button>
            <button class="btn btn-secondary btn-sm py-0.5 text-[11px]" @click="openBatchEditDialog">
              批量整理
            </button>
            <button class="btn btn-danger btn-sm py-0.5 text-[11px]" @click="handleDeleteChecked">
              删除
            </button>
            <button
              class="px-1 text-[11px] text-gray-500 hover:text-gray-800 dark:text-dark-400 dark:hover:text-white"
              @click="checkedAccounts = []"
            >
              取消
            </button>
          </div>

          <div class="flex min-w-0 flex-1 items-center gap-2 text-[11px] text-gray-500 dark:text-dark-400">
            <span class="hidden truncate md:inline">
              {{ selectedGroupLabel }} · {{ selectedAccountEmail || '全部邮箱' }}
            </span>
            <div v-if="hasActiveQueue" class="flex min-w-[110px] max-w-[180px] flex-1 items-center gap-1.5">
              <span class="spinner h-3 w-3 shrink-0 text-primary-500"></span>
              <div class="progress flex-1">
                <div class="progress-bar" :style="{ width: `${dashboard?.overview.queue.percent ?? 0}%` }"></div>
              </div>
              <span class="shrink-0 font-mono text-[10px]">{{ dashboard?.overview.queue.percent ?? 0 }}%</span>
            </div>
          </div>

          <input
            v-model="searchTerm"
            class="input w-full py-1.5 text-xs sm:w-52 lg:w-64"
            type="text"
            placeholder="搜索邮箱 / 主题 / 发件人"
          />
          <input ref="fileInput" class="hidden" type="file" accept=".txt" @change="handleImportFile" />
        </div>

        <div class="card-body flex-1 overflow-x-auto overflow-y-hidden p-0">
          <div class="mail-workbench" :style="{ '--taxonomy-width': `${taxonomyPaneWidth}px` }">
            <aside class="mail-pane border-r border-gray-100 dark:border-dark-800">
              <div class="pane-scroll space-y-3 py-2">
                <div>
                  <div class="mb-1 flex items-center justify-between gap-2 px-1">
                    <button
                      class="flex items-center gap-1 text-[12px] font-semibold text-gray-700 dark:text-dark-200"
                      @click="groupSectionOpen = !groupSectionOpen"
                    >
                      <span>{{ groupSectionOpen ? '▾' : '▸' }}</span>
                      <span>分组</span>
                    </button>
                    <button class="btn btn-secondary btn-sm px-2 py-1" @click="handleCreateGroup">+</button>
                  </div>
                  <div v-if="groupSectionOpen" class="space-y-1">
                    <button
                      v-for="group in groupOptions"
                      :key="group.key"
                      class="flex w-full items-center gap-1.5 rounded-lg px-2 py-1.5 text-left text-[12px] transition-all duration-200"
                      :class="
                        selectedGroupKey === group.key
                          ? 'bg-primary-50 text-primary-700 dark:bg-primary-900/10 dark:text-primary-300'
                          : 'text-gray-600 hover:bg-gray-50 dark:text-dark-300 dark:hover:bg-dark-800/60'
                      "
                      @click="selectGroup(group.key)"
                      @contextmenu.prevent="openGroupContextMenu($event, group)"
                    >
                      <span
                        class="inline-block h-2 w-2 flex-shrink-0 rounded-full"
                        :style="{ backgroundColor: group.color || '#D6EAF8' }"
                      ></span>
                      <span class="min-w-0 flex-1 truncate">{{ group.label }}</span>
                      <span v-if="group.locked" class="flex-shrink-0 text-[10px] text-amber-600 dark:text-amber-300">锁</span>
                      <span class="flex-shrink-0 text-[10px] opacity-70">({{ group.accountCount }})</span>
                    </button>
                  </div>
                </div>

                <div>
                  <div class="mb-1 flex items-center justify-between gap-2 px-1">
                    <button
                      class="flex items-center gap-1 text-[12px] font-semibold text-gray-700 dark:text-dark-200"
                      @click="tagSectionOpen = !tagSectionOpen"
                    >
                      <span>{{ tagSectionOpen ? '▾' : '▸' }}</span>
                      <span>标签</span>
                    </button>
                    <button class="btn btn-secondary btn-sm px-2 py-1" @click="handleCreateTag">+</button>
                  </div>
                  <div v-if="tagSectionOpen" class="space-y-1">
                    <button
                      class="flex w-full items-center gap-1.5 rounded-lg px-2 py-1.5 text-left text-[12px] transition-all duration-200"
                      :class="
                        !selectedTagKey
                          ? 'bg-primary-50 text-primary-700 dark:bg-primary-900/10 dark:text-primary-300'
                          : 'text-gray-600 hover:bg-gray-50 dark:text-dark-300 dark:hover:bg-dark-800/60'
                      "
                      @click="selectTag('')"
                    >
                      <span class="inline-block h-2 w-2 flex-shrink-0 rounded-full bg-gray-300"></span>
                      <span class="min-w-0 flex-1 truncate">全部标签</span>
                    </button>
                    <button
                      v-for="tag in tagOptions"
                      :key="tag.key"
                      class="flex w-full items-center gap-1.5 rounded-lg px-2 py-1.5 text-left text-[12px] transition-all duration-200"
                      :class="
                        selectedTagKey === tag.key
                          ? 'bg-primary-50 text-primary-700 dark:bg-primary-900/10 dark:text-primary-300'
                          : 'text-gray-600 hover:bg-gray-50 dark:text-dark-300 dark:hover:bg-dark-800/60'
                      "
                      @click="selectTag(tag.key)"
                      @contextmenu.prevent="openTagContextMenu($event, tag)"
                    >
                      <span
                        class="inline-block h-2 w-2 flex-shrink-0 rounded-full"
                        :style="{ backgroundColor: tag.color || '#BFDBFE' }"
                      ></span>
                      <span class="min-w-0 flex-1 truncate">{{ tag.label }}</span>
                      <span class="flex-shrink-0 text-[10px] opacity-70">({{ tag.accountCount }})</span>
                    </button>
                  </div>
                </div>
              </div>
              <div class="pane-resizer" title="拖拽调整分组栏宽度" @mousedown.prevent="startTaxonomyResize"></div>
            </aside>

            <aside class="mail-pane border-r border-gray-100 dark:border-dark-800">
              <div class="pane-toolbar">
                <label class="inline-flex items-center gap-2 text-xs text-gray-700 dark:text-dark-300">
                  <input
                    :checked="allChecked"
                    type="checkbox"
                    @change="toggleAllAccounts(($event.target as HTMLInputElement).checked)"
                  />
                  全选
                </label>
                <button class="btn btn-secondary btn-sm px-2 py-1" @click="filterAllMails">全部邮件</button>
              </div>

              <div v-if="selectedAccount" class="pane-status">
                <div class="flex items-center justify-between gap-2">
                  <div class="flex min-w-0 items-center gap-1">
                    <span class="truncate font-medium text-gray-700 dark:text-dark-200">{{ selectedAccount.email }}</span>
                    <span
                      v-if="isImapModeAccount(selectedAccount)"
                      role="button"
                      tabindex="0"
                      title="当前仍为 IMAP 模式，建议升级为 Graph API 管理（更快更稳且支持 Delta 增量同步），点击立即进行 Graph 重新授权"
                      class="inline-flex h-3.5 w-3.5 shrink-0 cursor-pointer items-center justify-center rounded-full bg-red-500 text-[9px] font-bold leading-none text-white transition-transform hover:scale-110 hover:bg-red-600"
                      @click.stop="startGraphReauthForEmail(selectedAccount.email)"
                    >
                      !
                    </span>
                  </div>
                  <span class="shrink-0 text-[10px]">{{ selectedAccount.auth_method || '-' }} · {{ selectedAccount.status }}</span>
                </div>
                <div
                  v-if="selectedAccount.last_error_summary"
                  class="mt-1 flex items-center gap-2 text-red-500"
                >
                  <span class="truncate">{{ selectedAccount.last_error_summary }}</span>
                  <button
                    class="shrink-0 rounded border border-red-200 px-1.5 py-0.5 text-[10px] text-red-500 hover:bg-red-50 dark:border-red-800/50 dark:hover:bg-red-900/20"
                    @click="openAccountDetail(selectedAccount)"
                  >
                    详情
                  </button>
                </div>
              </div>

              <div ref="accountListRef" class="pane-scroll overflow-hidden">
                <button
                  v-for="account in paginatedAccounts"
                  :key="account.email"
                  class="account-row"
                  :class="{ 'account-row-active': selectedAccountEmail === account.email }"
                  @click="filterAccount(account.email)"
                  @contextmenu.prevent="openContextMenu($event, account.email)"
                >
                  <input
                    type="checkbox"
                    :checked="checkedAccounts.includes(account.email)"
                    @click.stop
                    @change="toggleAccount(account.email, ($event.target as HTMLInputElement).checked)"
                  />
                  <span
                    class="inline-block h-2 w-2 shrink-0 rounded-full"
                    :style="{ backgroundColor: account.flag_color || '#CBD5E1' }"
                  ></span>
                  <div class="min-w-0 flex-1 text-left">
                    <div class="flex min-w-0 items-center gap-1">
                      <span class="truncate text-[12px] font-medium" :class="statusTextClass(account.status)">
                        {{ account.index }}. {{ account.email }}
                      </span>
                      <span
                        v-if="isImapModeAccount(account)"
                        role="button"
                        tabindex="0"
                        title="当前仍为 IMAP 模式，建议升级为 Graph API 管理（更快更稳且支持 Delta 增量同步），点击立即进行 Graph 重新授权"
                        class="inline-flex h-3.5 w-3.5 shrink-0 cursor-pointer items-center justify-center rounded-full bg-red-500 text-[9px] font-bold leading-none text-white transition-transform hover:scale-110 hover:bg-red-600"
                        @click.stop="startGraphReauthForEmail(account.email)"
                      >
                        !
                      </span>
                    </div>
                    <div class="mt-0.5 flex items-center gap-1.5 text-[10px] text-gray-500 dark:text-dark-400">
                      <span>{{ account.group_name }}</span>
                      <span>·</span>
                      <span>{{ account.status }}</span>
                      <span v-if="account.unseen_count > 0" class="badge badge-primary px-2 py-0">
                        未读 {{ account.unseen_count }}
                      </span>
                    </div>
                    <div class="mt-1 flex min-h-[16px] items-center gap-1 overflow-hidden whitespace-nowrap">
                      <template v-if="visibleAccountTags(account).length">
                        <span
                          v-for="tagName in visibleAccountTags(account)"
                          :key="tagName"
                          class="inline-flex max-w-[92px] items-center gap-1 truncate rounded-full px-1.5 py-0 text-[10px]"
                          :style="tagPillStyle(tagName)"
                        >
                          <span class="inline-block h-1.5 w-1.5 rounded-full" :style="{ backgroundColor: tagColor(tagName) }"></span>
                          {{ tagName }}
                        </span>
                        <span
                          v-if="account.tags.length > visibleAccountTags(account).length"
                          class="flex-shrink-0 cursor-pointer rounded-md px-1 text-[10px] text-gray-400 hover:bg-gray-100 dark:text-dark-500 dark:hover:bg-dark-700"
                          @mouseenter.stop="openAccountMetaPopover($event, account)"
                          @mouseleave="scheduleCloseAccountMetaPopover"
                        >
                          +{{ account.tags.length - visibleAccountTags(account).length }}
                        </span>
                      </template>
                      <span
                        v-if="account.note"
                        class="flex-shrink-0 cursor-pointer rounded-md px-1 text-[10px] font-semibold text-amber-500 hover:bg-amber-50 dark:hover:bg-amber-900/10"
                        @mouseenter.stop="openAccountMetaPopover($event, account)"
                        @mouseleave="scheduleCloseAccountMetaPopover"
                      >
                        备
                      </span>
                    </div>
                  </div>
                  <button
                    class="rounded-md px-1.5 py-0.5 text-[10px] text-gray-500 transition-colors hover:bg-gray-100 hover:text-gray-700 dark:hover:bg-dark-700 dark:hover:text-dark-200"
                    @click.stop="copyEmail(account.email)"
                  >
                    复制
                  </button>
                </button>

                <div
                  v-if="isInitialLoading"
                  class="empty-state rounded-2xl border border-dashed border-gray-200 py-8 dark:border-dark-700"
                >
                  <span class="spinner mb-2 h-5 w-5"></span>
                  <div class="empty-state-title text-sm">正在加载邮箱...</div>
                  <div class="empty-state-description text-xs">正在同步分组、账号与状态信息。</div>
                </div>
                <div
                  v-else-if="!paginatedAccounts.length"
                  class="empty-state rounded-2xl border border-dashed border-gray-200 py-8 dark:border-dark-700"
                >
                  <div class="empty-state-title text-sm">当前分组没有邮箱</div>
                  <div class="empty-state-description text-xs">创建分组后可在邮箱右键菜单中分配。</div>
                </div>
              </div>

              <div class="border-t border-gray-100 px-3 py-2 dark:border-dark-800">
                <div class="flex items-center justify-between text-[11px] text-gray-500 dark:text-dark-400">
                  <span>邮箱 {{ accountPage }}/{{ totalAccountPages }}</span>
                  <div class="flex items-center gap-1.5">
                    <button class="btn btn-secondary btn-sm px-2 py-1" :disabled="accountPage <= 1" @click="accountPage--">
                      上一页
                    </button>
                    <button
                      class="btn btn-secondary btn-sm px-2 py-1"
                      :disabled="accountPage >= totalAccountPages"
                      @click="accountPage++"
                    >
                      下一页
                    </button>
                  </div>
                </div>
              </div>
            </aside>

            <section class="mail-pane border-r border-gray-100 dark:border-dark-800">
              <div class="pane-toolbar">
                <div class="min-w-0">
                  <div class="text-sm font-semibold text-gray-900 dark:text-white">邮件列表</div>
                  <div class="text-[11px] text-gray-500 dark:text-dark-400">
                    {{ visibleMailsAll.length }} 封
                  </div>
                </div>
                <div class="flex items-center gap-1.5">
                  <button
                    v-if="selectedAccount?.can_send_graph"
                    class="btn btn-primary btn-sm px-2.5 py-1"
                    @click="openComposeModal(selectedAccount.email)"
                  >
                    写邮件
                  </button>
                  <button class="btn btn-secondary btn-sm px-2 py-1" @click="refreshState()">刷新</button>
                </div>
              </div>

              <div
                v-if="checkedMailKeys.length > 0"
                class="flex flex-wrap items-center justify-between gap-2 border-b border-primary-100 bg-primary-50/70 px-3 py-1.5 text-[11px] dark:border-primary-900/40 dark:bg-primary-900/15"
              >
                <div class="flex items-center gap-2 font-medium text-primary-700 dark:text-primary-300">
                  <span>已选 {{ checkedMailKeys.length }} 封</span>
                  <button class="underline hover:opacity-80" @click="toggleSelectAllPageMails">
                    {{ allPageMailsChecked ? '取消全选本页' : '全选本页' }}
                  </button>
                  <button class="text-gray-500 hover:text-gray-700 dark:text-dark-400" @click="checkedMailKeys = []">
                    清空
                  </button>
                </div>
                <div class="flex items-center gap-1.5">
                  <button
                    class="btn btn-secondary btn-sm px-2 py-0.5 text-[11px]"
                    :disabled="markingMailsRead"
                    @click="handleMarkCheckedMailsRead(true)"
                  >
                    {{ markingMailsRead ? '处理中...' : '设为已读' }}
                  </button>
                  <button
                    class="btn btn-danger btn-sm px-2 py-0.5 text-[11px]"
                    :disabled="deletingMails"
                    @click="confirmDeleteMails(checkedMailKeys)"
                  >
                    {{ deletingMails ? '删除中...' : '删除' }}
                  </button>
                </div>
              </div>

              <div ref="mailListRef" class="pane-scroll overflow-hidden space-y-3">
                <div v-for="group in groupedMails" :key="group.label">
                  <div class="mb-1 px-1 text-[10px] font-semibold uppercase tracking-wider text-gray-400">
                    {{ group.label }}
                  </div>
                  <div
                    v-for="mail in group.items"
                    :key="mail.local_key"
                    class="mail-row cursor-pointer"
                    :class="{
                      'mail-row-unread': mail.is_unread,
                      'mail-row-active': selectedMailKey === mail.local_key,
                    }"
                    @click="handleOpenMail(mail)"
                  >
                    <div class="flex items-start gap-2">
                      <input
                        type="checkbox"
                        class="mt-1 shrink-0"
                        :checked="checkedMailKeys.includes(mail.local_key)"
                        @click.stop
                        @change="toggleMailChecked(mail.local_key, ($event.target as HTMLInputElement).checked)"
                      />
                      <button
                        class="mt-[1px] text-sm leading-none transition-colors"
                        :class="mail.is_starred ? 'text-amber-400' : 'text-gray-300 hover:text-amber-300'"
                        @click.stop="handleToggleStar(mail)"
                      >
                        {{ mail.is_starred ? '★' : '☆' }}
                      </button>
                      <div class="min-w-0 flex-1">
                        <div class="flex items-center gap-1.5">
                          <div
                            class="min-w-0 flex-1 truncate text-[12px]"
                            :class="
                              mail.is_unread
                                ? 'font-semibold text-gray-900 dark:text-white'
                                : 'text-gray-600 dark:text-dark-300'
                            "
                          >
                            {{ mail.subject }}
                          </div>
                          <span
                            v-if="mail.has_attachments"
                            class="shrink-0 rounded bg-sky-50 px-1 py-0 text-[10px] text-sky-600 dark:bg-sky-900/30 dark:text-sky-300"
                            title="包含附件"
                          >
                            📎
                          </span>
                        </div>
                        <div class="mt-0.5 flex items-center gap-1.5 truncate text-[10px] text-gray-500 dark:text-dark-400">
                          <span class="badge px-2 py-0" :class="folderBadgeClass(mail.folder)">{{ mail.folder }}</span>
                          <span class="truncate">{{ mail.from_text }}</span>
                          <span>|</span>
                          <span>{{ mail.account_email }}</span>
                          <span>|</span>
                          <span>{{ mail.date_text }}</span>
                        </div>
                        <div
                          v-if="mail.verification_codes?.length"
                          class="mt-1 flex flex-wrap items-center gap-1"
                        >
                          <button
                            v-for="code in mail.verification_codes.slice(0, 2)"
                            :key="`${mail.local_key}-${code.code}`"
                            class="rounded-full bg-cyan-50 px-2 py-0.5 text-[10px] font-semibold text-cyan-700 hover:bg-cyan-100 dark:bg-cyan-900/20 dark:text-cyan-300"
                            @click.stop="copyVerificationCode(code.code)"
                          >
                            验证码 {{ code.code }}
                          </button>
                        </div>
                      </div>
                      <span
                        v-if="mail.is_unread"
                        class="mt-1 h-1.5 w-1.5 flex-shrink-0 rounded-full bg-primary-500"
                      ></span>
                    </div>
                  </div>
                </div>

                <div
                  v-if="isInitialLoading"
                  class="empty-state rounded-2xl border border-dashed border-gray-200 py-8 dark:border-dark-700"
                >
                  <span class="spinner mb-2 h-5 w-5"></span>
                  <div class="empty-state-title text-sm">正在加载邮件...</div>
                  <div class="empty-state-description text-xs">正在读取本地缓存与收件状态。</div>
                </div>
                <div
                  v-else-if="!groupedMails.length"
                  class="empty-state rounded-2xl border border-dashed border-gray-200 py-8 dark:border-dark-700"
                >
                  <Icon name="inbox" size="lg" class="empty-state-icon" />
                  <div class="empty-state-title text-sm">暂无邮件</div>
                  <div class="empty-state-description text-xs">请先登录并收件，或切换到其他筛选。</div>
                </div>
              </div>

              <div class="border-t border-gray-100 px-3 py-2 dark:border-dark-800">
                <div class="flex items-center justify-between text-[11px] text-gray-500 dark:text-dark-400">
                  <span>邮件 {{ mailPage }}/{{ totalMailPages }}</span>
                  <div class="flex items-center gap-1.5">
                    <button class="btn btn-secondary btn-sm px-2 py-1" :disabled="mailPage <= 1" @click="mailPage--">
                      上一页
                    </button>
                    <button class="btn btn-secondary btn-sm px-2 py-1" :disabled="mailPage >= totalMailPages" @click="mailPage++">
                      下一页
                    </button>
                  </div>
                </div>
              </div>
            </section>

            <section class="mail-pane">
              <div class="pane-toolbar">
                <div class="min-w-0">
                  <div class="truncate text-sm font-semibold text-gray-900 dark:text-white">
                    {{ selectedMailDetail?.subject || '正文预览' }}
                  </div>
                  <div class="truncate text-[11px] text-gray-500 dark:text-dark-400">
                    {{
                      selectedMailDetail
                        ? compactMailMeta(selectedMailDetail)
                        : '等待选择邮件'
                    }}
                  </div>
                </div>
                <div class="flex items-center gap-2">
                  <button
                    v-if="selectedMailDetail"
                    class="text-lg leading-none"
                    :class="selectedMailDetail.is_starred ? 'text-amber-400' : 'text-gray-300 hover:text-amber-300'"
                    @click="handleToggleStar(selectedMailDetail)"
                  >
                    {{ selectedMailDetail.is_starred ? '★' : '☆' }}
                  </button>
                  <button
                    v-if="selectedMailDetail?.body_text || selectedMailDetail?.body_html"
                    class="btn btn-secondary btn-sm px-2 py-1"
                    :disabled="translatingBody"
                    @click="handleTranslateBody"
                  >
                    {{
                      (showingRawBody ? showingTranslatedHtml : showingTranslatedBody)
                        ? '查看原文'
                        : translatingBody
                          ? '翻译中...'
                          : showingRawBody
                            ? '翻译 HTML'
                            : '翻译正文'
                    }}
                  </button>
                  <button
                    v-if="selectedMailKey"
                    class="btn btn-secondary btn-sm px-2 py-1"
                    :disabled="loadingRawBody"
                    @click="handleRawBody"
                  >
                    {{ showingRawBody ? '文本加载' : loadingRawBody ? '加载中...' : '原始加载' }}
                  </button>
                  <button
                    v-if="selectedMailKey"
                    class="btn btn-secondary btn-sm px-2 py-1"
                    @click="refreshMailBody"
                  >
                    刷新正文
                  </button>
                  <button
                    v-if="selectedMailDetail"
                    class="btn btn-ghost btn-sm px-2 py-1 text-red-500 hover:bg-red-50 hover:text-red-600 dark:text-red-400 dark:hover:bg-red-900/20"
                    :disabled="deletingMails"
                    @click="confirmDeleteMails([selectedMailDetail.local_key])"
                  >
                    删除
                  </button>
                </div>
              </div>

              <div
                v-if="selectedMailDetail?.verification_codes?.length || showBodyTaskBar"
                class="shrink-0 border-b border-gray-100 px-3 py-2 dark:border-dark-800"
              >
                <div
                  v-if="selectedMailDetail?.verification_codes?.length"
                  class="flex flex-wrap items-center gap-2 rounded-lg border border-cyan-100 bg-cyan-50/70 px-2.5 py-1.5 text-xs text-cyan-800 dark:border-cyan-900/50 dark:bg-cyan-900/10 dark:text-cyan-200"
                  :class="{ 'mb-2': showBodyTaskBar }"
                >
                  <span class="font-semibold">提取验证码</span>
                  <button
                    v-for="code in selectedMailDetail.verification_codes"
                    :key="`${selectedMailDetail.local_key}-${code.code}`"
                    class="rounded-md bg-white px-2 py-0.5 font-mono font-semibold text-cyan-700 shadow-sm hover:bg-cyan-100 dark:bg-dark-800 dark:text-cyan-300"
                    :title="`置信度 ${Math.round(code.confidence * 100)}% · ${code.source}`"
                    @click="copyVerificationCode(code.code)"
                  >
                    {{ code.code }}
                  </button>
                </div>
                <template v-if="showBodyTaskBar">
                  <div class="mb-1 text-[11px] text-gray-500 dark:text-dark-400">
                    {{ bodyStatusText }}
                  </div>
                  <div class="progress h-1">
                    <div class="progress-bar" :style="{ width: `${bodyProgress}%` }"></div>
                  </div>
                </template>
              </div>

              <div class="pane-scroll">
                <transition name="mail-detail-fade" mode="out-in">
                  <div
                    v-if="!selectedMailDetail && !openingMail"
                    key="mail-empty"
                    class="empty-state rounded-2xl border border-dashed border-gray-200 py-10 dark:border-dark-700"
                  >
                    <Icon name="mail" size="lg" class="empty-state-icon" />
                    <div class="empty-state-title text-sm">请选择一封邮件</div>
                    <div class="empty-state-description text-xs">正文将被后台下载并写入本地缓存。</div>
                  </div>

                  <div
                    v-else-if="isMailBodyLoading"
                    :key="`mail-loading-${selectedMailKey}`"
                    class="rounded-xl bg-gray-50/50 p-4 dark:bg-dark-800/40"
                  >
                    <div class="mb-4 flex items-center gap-2 text-xs text-primary-600 dark:text-primary-400">
                      <span class="spinner h-3.5 w-3.5"></span>
                      <span>{{ openingMail ? '正在切换并加载邮件...' : bodyStatusText || '正在下载正文...' }}</span>
                    </div>
                    <div class="space-y-2.5">
                      <div class="mail-skeleton-line h-4 w-3/5"></div>
                      <div class="mail-skeleton-line h-3 w-11/12"></div>
                      <div class="mail-skeleton-line h-3 w-full"></div>
                      <div class="mail-skeleton-line h-3 w-4/5"></div>
                      <div class="mail-skeleton-line h-3 w-2/3"></div>
                    </div>
                  </div>

                  <div
                    v-else-if="selectedMailDetail"
                    :key="`mail-content-${selectedMailDetail.local_key}-${showingRawBody ? 'html' : 'text'}`"
                    class="flex h-full min-h-0 flex-col"
                  >
                    <div
                      v-if="selectedMailDetail.attachments?.length"
                      class="mail-attachments-box shrink-0"
                    >
                      <div class="mb-2 flex items-center justify-between gap-2">
                        <div class="flex items-center gap-1.5 text-xs font-semibold text-gray-800 dark:text-dark-100">
                          <span>📎 附件</span>
                          <span class="rounded-full bg-gray-200/80 px-1.5 py-0 text-[10px] text-gray-600 dark:bg-dark-700 dark:text-dark-300">
                            {{ selectedMailDetail.attachments.length }}
                          </span>
                        </div>
                        <button
                          v-if="selectedMailDetail.attachments.length > 1"
                          class="btn btn-primary btn-sm px-2.5 py-0.5 text-[11px]"
                          :disabled="downloadingAllAttachments"
                          @click="handleDownloadAllAttachments(selectedMailDetail)"
                        >
                          {{ downloadingAllAttachments ? '打包中...' : '全部打包下载 (.zip)' }}
                        </button>
                      </div>
                      <div class="grid gap-1.5 sm:grid-cols-2">
                        <div
                          v-for="att in selectedMailDetail.attachments"
                          :key="att.id"
                          class="mail-attachment-item"
                        >
                          <div class="min-w-0 flex-1">
                            <div class="truncate font-medium text-gray-900 dark:text-white" :title="att.name">
                              {{ att.name }}
                            </div>
                            <div class="mt-0.5 flex flex-wrap items-center gap-1.5 text-[10px] text-gray-500 dark:text-dark-400">
                              <span>{{ formatAttachmentSize(att.size) }}</span>
                              <span v-if="att.is_inline" class="rounded bg-amber-100 px-1 text-amber-700 dark:bg-amber-900/30 dark:text-amber-300">
                                内联
                              </span>
                            </div>
                          </div>
                          <button
                            class="btn btn-secondary btn-sm shrink-0 px-2 py-0.5 text-[11px]"
                            :disabled="downloadingAttachmentId === att.id"
                            @click="handleDownloadAttachment(selectedMailDetail, att)"
                          >
                            {{ downloadingAttachmentId === att.id ? '下载中...' : '下载' }}
                          </button>
                        </div>
                      </div>
                    </div>

                    <div v-if="showingRawBody" class="mail-body mail-html-body flex-1 min-h-0">
                      <div
                        v-if="hasBlockedRemoteImages && !allowRemoteImages"
                        class="mb-3 rounded-xl border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-700 dark:border-amber-800/60 dark:bg-amber-900/10 dark:text-amber-300"
                      >
                        邮件包含远程图片，已默认拦截。
                        <button class="ml-2 font-semibold underline" @click="allowRemoteImages = true">加载远程图片</button>
                      </div>
                      <iframe class="mail-html-frame" sandbox="allow-popups allow-popups-to-escape-sandbox" :srcdoc="displayedRawHtml"></iframe>
                    </div>
                    <pre v-else class="mail-body flex-1">{{ displayedMailBody }}</pre>
                  </div>
                </transition>
              </div>
            </section>
          </div>
        </div>
      </section>

      <div
        v-if="contextMenu.visible"
        class="dropdown fixed z-[70] w-56 p-0"
        :style="{ left: `${contextMenu.x}px`, top: `${contextMenu.y}px` }"
        @click.stop
      >
        <template v-if="contextMenu.kind === 'account'">
          <div class="px-3 py-2 text-xs font-semibold text-gray-500 dark:text-dark-400">账号操作</div>
          <button class="dropdown-item w-full" @click="openEditAccountFromMenu">编辑账号</button>
          <button
            v-if="accountCanSendGraph(contextMenu.email)"
            class="dropdown-item w-full"
            @click="openComposeFromMenu"
          >
            写邮件 (Graph)
          </button>
          <button class="dropdown-item w-full" @click="runSingleReceive(contextMenu.email)">收件</button>
          <button class="dropdown-item w-full" @click="runSingleRelogin(contextMenu.email)">重新登录</button>
          <button class="dropdown-item w-full" @click="openGraphReauthFromMenu">Graph 重新授权</button>
          <div
            class="relative"
            @mouseenter="contextSubmenuOpen = true"
            @mouseleave="contextSubmenuOpen = false"
          >
            <button class="dropdown-item flex w-full items-center justify-between">
              <span>设置</span>
              <span class="text-xs text-gray-400">▶</span>
            </button>
            <div
              v-if="contextSubmenuOpen"
              class="dropdown absolute top-0 z-[80] w-80 p-3 before:absolute before:top-0 before:bottom-0 before:w-4 before:bg-transparent"
              :class="
                contextMenu.submenu_side === 'left'
                  ? 'right-full -mr-1 before:-right-4'
                  : 'left-full -ml-1 before:-left-4'
              "
              @click.stop
            >
              <div class="space-y-3">
                <div>
                  <div class="mb-2 text-[11px] font-semibold uppercase tracking-wider text-gray-500 dark:text-dark-400">
                    移动到分组
                  </div>
                  <div class="grid grid-cols-2 gap-1.5">
                    <button
                      v-for="groupName in groupAssignmentOptions"
                      :key="groupName"
                      class="rounded-lg border border-gray-200 px-2 py-1.5 text-left text-xs hover:bg-gray-50 dark:border-dark-700 dark:hover:bg-dark-700/60"
                      @click="assignGroupFromMenu(groupName)"
                    >
                      {{ groupName }}
                    </button>
                  </div>
                </div>

                <div>
                  <div class="mb-2 text-[11px] font-semibold uppercase tracking-wider text-gray-500 dark:text-dark-400">
                    设置标签
                  </div>
                  <div class="grid max-h-32 grid-cols-2 gap-1.5 overflow-y-auto">
                    <button
                      v-for="tag in customTags"
                      :key="tag.name"
                      class="rounded-lg border border-gray-200 px-2 py-1.5 text-left text-xs hover:bg-gray-50 dark:border-dark-700 dark:hover:bg-dark-700/60"
                      @click="toggleTagFromMenu(tag.name)"
                    >
                      <span class="inline-flex items-center gap-1.5">
                        <span class="inline-block h-2 w-2 rounded-full" :style="{ backgroundColor: tag.color }"></span>
                        <span class="truncate">{{ accountHasTag(contextMenu.email, tag.name) ? '✓ ' : '' }}{{ tag.name }}</span>
                      </span>
                    </button>
                  </div>
                </div>

                <div>
                  <div class="mb-2 text-[11px] font-semibold uppercase tracking-wider text-gray-500 dark:text-dark-400">
                    旗标
                  </div>
                  <div class="grid grid-cols-4 gap-2">
                    <button
                      v-for="flag in flagOptions"
                      :key="flag.label"
                      class="flex flex-col items-center gap-1 rounded-lg border border-gray-200 px-2 py-2 text-[10px] hover:bg-gray-50 dark:border-dark-700 dark:hover:bg-dark-700/60"
                      @click="applyFlag(flag.color)"
                    >
                      <span
                        class="inline-block h-3.5 w-3.5 rounded-full"
                        :style="{ backgroundColor: flag.color || '#CBD5E1' }"
                      ></span>
                      <span class="truncate">{{ flag.label }}</span>
                    </button>
                  </div>
                </div>
              </div>
            </div>
          </div>
        </template>

        <template v-else-if="contextMenu.kind === 'group'">
          <div class="px-3 py-2 text-xs font-semibold text-gray-500 dark:text-dark-400">分组操作</div>
          <button class="dropdown-item w-full" @click="openGroupEditor('edit')">编辑分组</button>
          <button class="dropdown-item w-full text-red-600 dark:text-red-400" @click="handleDeleteGroup">删除分组</button>
        </template>

        <template v-else-if="contextMenu.kind === 'tag'">
          <div class="px-3 py-2 text-xs font-semibold text-gray-500 dark:text-dark-400">标签操作</div>
          <button class="dropdown-item w-full" @click="openTagEditor('edit')">编辑标签</button>
          <button class="dropdown-item w-full text-red-600 dark:text-red-400" @click="handleDeleteTag">删除标签</button>
        </template>
      </div>

      <div
        v-if="accountMetaPopover.visible"
        class="dropdown fixed z-[75] w-80 p-3"
        :style="{ left: `${accountMetaPopover.x}px`, top: `${accountMetaPopover.y}px` }"
        @mouseenter="cancelCloseAccountMetaPopover"
        @mouseleave="closeAccountMetaPopover"
      >
        <div class="space-y-3 text-xs">
          <div>
            <div class="mb-1 font-semibold text-gray-900 dark:text-white">{{ accountMetaPopover.account?.email }}</div>
            <div class="text-gray-500 dark:text-dark-400">分组：{{ accountMetaPopover.account?.group_name || '未分组' }}</div>
            <div v-if="accountMetaPopover.account?.token_expires_at || accountMetaPopover.account?.last_token_rotated_at" class="mt-1 space-y-0.5 text-[11px] text-gray-500 dark:text-dark-400">
              <div v-if="accountMetaPopover.account?.last_token_rotated_at">
                最近轮换：{{ accountMetaPopover.account.last_token_rotated_at }}
              </div>
              <div v-if="accountMetaPopover.account?.token_expires_at">
                预计到期：{{ accountMetaPopover.account.token_expires_at }}
              </div>
            </div>
          </div>
          <div>
            <div class="mb-1 text-[11px] font-semibold uppercase tracking-wider text-gray-500 dark:text-dark-400">全部标签</div>
            <div class="flex flex-wrap gap-1.5">
              <span
                v-for="tagName in accountMetaPopover.account?.tags || []"
                :key="tagName"
                class="inline-flex items-center gap-1 rounded-full px-1.5 py-0.5 text-[10px]"
                :style="tagPillStyle(tagName)"
              >
                <span class="inline-block h-1.5 w-1.5 rounded-full" :style="{ backgroundColor: tagColor(tagName) }"></span>
                {{ tagName }}
              </span>
              <span v-if="!(accountMetaPopover.account?.tags || []).length" class="text-gray-400 dark:text-dark-500">无标签</span>
            </div>
          </div>
          <div v-if="accountMetaPopover.account?.note">
            <div class="mb-1 flex items-center justify-between gap-2">
              <span class="text-[11px] font-semibold uppercase tracking-wider text-gray-500 dark:text-dark-400">备注</span>
              <button class="btn btn-secondary btn-sm px-2 py-1" @click="copyAccountNote(accountMetaPopover.account.note)">复制备注</button>
            </div>
            <div class="max-h-40 overflow-y-auto whitespace-pre-wrap rounded-xl border border-gray-100 bg-gray-50/70 px-3 py-2 text-[11px] text-gray-700 dark:border-dark-700 dark:bg-dark-800/60 dark:text-dark-200">
              {{ accountMetaPopover.account.note }}
            </div>
          </div>
        </div>
      </div>

      <transition name="modal">
        <div v-if="detailDialog" class="modal-overlay" @click.self="detailDialog = null">
          <div class="modal-content max-w-2xl">
            <div class="modal-header">
              <div class="modal-title">{{ detailDialog.title }}</div>
              <button class="btn btn-secondary btn-sm px-2 py-1" @click="detailDialog = null">关闭</button>
            </div>
            <div class="modal-body">
              <pre class="mail-body">{{ detailDialog.body }}</pre>
            </div>
          </div>
        </div>
      </transition>

      <transition name="modal">
        <div v-if="taskCenterOpen" class="modal-overlay" @click.self="taskCenterOpen = false">
          <div class="modal-content max-w-4xl">
            <div class="modal-header">
              <div class="modal-title">任务中心</div>
              <div class="flex items-center gap-2">
                <button class="btn btn-primary btn-sm px-2 py-1" @click="handleRunTokenRefresh(true)">
                  检查到期窗口 Token
                </button>
                <button class="btn btn-secondary btn-sm px-2 py-1" @click="handleRunTokenRefresh(false)">
                  全量刷新 Token
                </button>
                <button class="btn btn-secondary btn-sm px-2 py-1" @click="handleRunBackup">
                  立即备份账号
                </button>
                <button class="btn btn-secondary btn-sm px-2 py-1" @click="restoreBackupInput?.click()">
                  恢复备份
                </button>
                <button class="btn btn-secondary btn-sm px-2 py-1" @click="taskCenterOpen = false">关闭</button>
                <input
                  ref="restoreBackupInput"
                  class="hidden"
                  type="file"
                  accept=".zip,application/zip"
                  @change="handleRestoreBackupFile"
                />
              </div>
            </div>
            <div class="modal-body grid gap-6 lg:grid-cols-2">
              <section class="card p-4">
                <h3 class="mb-3 text-sm font-semibold text-gray-900 dark:text-white">Token 保活刷新</h3>
                <label class="mb-3 inline-flex items-center gap-2 text-sm">
                  <input v-model="taskSettings.token_refresh_enabled" type="checkbox" />
                  启用定时 Token 刷新
                </label>
                <div class="space-y-3">
                  <label class="block space-y-1.5">
                    <span class="text-xs text-gray-500 dark:text-dark-400">刷新策略</span>
                    <select v-model="taskSettings.token_refresh_mode" class="input text-xs">
                      <option value="expiry">按到期窗口每日检查（推荐）</option>
                      <option value="interval">固定周期全量刷新</option>
                    </select>
                  </label>
                  <label v-if="taskSettings.token_refresh_mode === 'expiry'" class="block space-y-1.5">
                    <span class="text-xs text-gray-500 dark:text-dark-400">提前刷新窗口（天）</span>
                    <input v-model.number="taskSettings.token_refresh_window_days" class="input" type="number" min="1" max="60" />
                  </label>
                  <label v-else class="block space-y-1.5">
                    <span class="text-xs text-gray-500 dark:text-dark-400">刷新间隔（分钟）</span>
                    <input v-model.number="taskSettings.token_refresh_interval_minutes" class="input" type="number" min="5" />
                  </label>
                  <label v-if="taskSettings.token_refresh_mode === 'expiry'" class="inline-flex items-center gap-2 text-xs text-gray-600 dark:text-dark-300">
                    <input v-model="taskSettings.token_refresh_include_unknown_expiry" type="checkbox" />
                    到期未知的存量账号也纳入每日检查
                  </label>
                </div>
              </section>

              <section class="card p-4">
                <h3 class="mb-3 text-sm font-semibold text-gray-900 dark:text-white">邮箱自动刷新</h3>
                <label class="mb-3 inline-flex items-center gap-2 text-sm">
                  <input v-model="taskSettings.auto_receive_enabled" type="checkbox" />
                  启用定时收件
                </label>
                <label class="block space-y-2">
                  <span class="text-xs text-gray-500 dark:text-dark-400">收件间隔（分钟）</span>
                  <input v-model.number="taskSettings.auto_receive_interval_minutes" class="input" type="number" min="5" />
                </label>
              </section>

              <section class="card p-4">
                <h3 class="mb-3 text-sm font-semibold text-gray-900 dark:text-white">自动备份</h3>
                <label class="mb-3 inline-flex items-center gap-2 text-sm">
                  <input v-model="taskSettings.backup_enabled" type="checkbox" />
                  启用定期备份
                </label>
                <div class="grid gap-3 md:grid-cols-2">
                  <label class="space-y-2">
                    <span class="text-xs text-gray-500 dark:text-dark-400">备份间隔（分钟）</span>
                    <input v-model.number="taskSettings.backup_interval_minutes" class="input" type="number" min="10" />
                  </label>
                  <label class="space-y-2">
                    <span class="text-xs text-gray-500 dark:text-dark-400">最大保留份数</span>
                    <input v-model.number="taskSettings.backup_keep_count" class="input" type="number" min="1" />
                  </label>
                </div>
                <label class="mt-3 block space-y-2">
                  <span class="text-xs text-gray-500 dark:text-dark-400">备份目录</span>
                  <input v-model="taskSettings.backup_directory" class="input" type="text" />
                </label>
                <div class="mt-3 space-y-2 text-xs leading-6 text-gray-500 dark:text-dark-400">
                  <p>自动备份会生成 ZIP 压缩包，包含账号明文备份、结构化账号备份和系统设置备份。</p>
                  <p>恢复备份时不会恢复邮件缓存与已读状态，只恢复账号、分组、标签、偏好与系统设置，并自动重新登录账号。</p>
                </div>
              </section>

              <section class="card p-4">
                <div class="mb-3 flex items-center justify-between">
                  <h3 class="text-sm font-semibold text-gray-900 dark:text-white">Token 刷新历史</h3>
                  <button class="btn btn-secondary btn-sm px-2 py-1" @click="loadTokenRefreshHistory">刷新历史</button>
                </div>
                <div class="max-h-80 space-y-2 overflow-y-auto">
                  <div
                    v-for="item in tokenRefreshHistory"
                    :key="item.id"
                    class="rounded-xl border border-gray-100 px-3 py-2 text-xs dark:border-dark-700"
                  >
                    <div class="flex items-center justify-between gap-2">
                      <span class="font-medium text-gray-900 dark:text-white">{{ item.created_at }}</span>
                      <span class="text-gray-500 dark:text-dark-400">{{ item.trigger_source }}</span>
                    </div>
                    <div class="mt-1 text-gray-500 dark:text-dark-400">
                      已轮换 {{ item.payload.rotated_count ?? 0 }} · 未轮换成功 {{ item.payload.verified_unrotated_count ?? item.payload.success_count ?? 0 }} · 失败 {{ item.payload.failed_count || 0 }}
                    </div>
                  </div>
                  <div v-if="!tokenRefreshHistory.length" class="text-xs text-gray-500 dark:text-dark-400">
                    暂无刷新历史
                  </div>
                </div>
              </section>
            </div>
            <div class="modal-footer">
              <button class="btn btn-primary" @click="saveTaskCenterSettings">保存任务设置</button>
            </div>
          </div>
        </div>
      </transition>

      <transition name="modal">
        <div v-if="editAccountOpen" class="modal-overlay" @click.self="editAccountOpen = false">
          <div class="modal-content max-w-3xl">
            <div class="modal-header">
              <div class="modal-title">编辑账号</div>
              <button class="btn btn-secondary btn-sm px-2 py-1" @click="editAccountOpen = false">关闭</button>
            </div>
            <div class="modal-body grid gap-4 md:grid-cols-2">
              <label class="space-y-2">
                <span class="text-xs text-gray-500 dark:text-dark-400">邮箱</span>
                <input v-model="editAccountForm.email" class="input" type="email" />
              </label>
              <label class="space-y-2">
                <span class="text-xs text-gray-500 dark:text-dark-400">密码</span>
                <input v-model="editAccountForm.password" class="input" type="text" />
              </label>
              <label class="space-y-2 md:col-span-2">
                <span class="text-xs text-gray-500 dark:text-dark-400">Client ID / 第三段凭据</span>
                <input v-model="editAccountForm.auth_code_or_client_id" class="input" type="text" />
              </label>
              <label class="space-y-2 md:col-span-2">
                <span class="text-xs text-gray-500 dark:text-dark-400">Refresh Token / OAuth Token</span>
                <textarea v-model="editAccountForm.token" class="input min-h-28"></textarea>
              </label>
              <label class="space-y-2">
                <span class="text-xs text-gray-500 dark:text-dark-400">IMAP Host</span>
                <input v-model="editAccountForm.imap_host" class="input" type="text" />
              </label>
              <label class="space-y-2">
                <span class="text-xs text-gray-500 dark:text-dark-400">IMAP Port</span>
                <input v-model.number="editAccountForm.imap_port" class="input" type="number" min="1" />
              </label>
              <label class="space-y-2">
                <span class="text-xs text-gray-500 dark:text-dark-400">分组</span>
                <select v-model="editAccountForm.group_name" class="input">
                  <option value="未分组">未分组</option>
                  <option v-for="group in customGroups" :key="group.name" :value="group.name">
                    {{ group.name }}
                  </option>
                </select>
              </label>
              <label class="space-y-2">
                <span class="text-xs text-gray-500 dark:text-dark-400">旗标色</span>
                <select v-model="editAccountForm.flag_color" class="input">
                  <option v-for="flag in flagOptions" :key="flag.label" :value="flag.color">
                    {{ flag.label }}
                  </option>
                </select>
              </label>
              <label class="space-y-2 md:col-span-2">
                <span class="text-xs text-gray-500 dark:text-dark-400">独立代理（可选，留空跟随分组代理或直连）</span>
                <select v-model="editAccountForm.proxy_id" class="input">
                  <option :value="null">默认（跟随分组设置或直连）</option>
                  <option v-for="proxy in availableProxies" :key="proxy.id" :value="proxy.id">
                    {{ proxy.name }} ({{ proxy.protocol }}://{{ proxy.host }}:{{ proxy.port }})
                  </option>
                </select>
              </label>
              <label class="space-y-2 md:col-span-2">
                <span class="text-xs text-gray-500 dark:text-dark-400">备注</span>
                <textarea v-model="editAccountForm.note" class="input min-h-24" placeholder="手动记录这个邮箱的备注信息"></textarea>
              </label>
              <div class="space-y-2 md:col-span-2">
                <span class="text-xs text-gray-500 dark:text-dark-400">标签</span>
                <div class="flex flex-wrap gap-2 rounded-xl border border-gray-200 p-3 dark:border-dark-700">
                  <label
                    v-for="tag in customTags"
                    :key="tag.name"
                    class="inline-flex items-center gap-1.5 text-xs"
                  >
                    <input v-model="editAccountForm.tags" :value="tag.name" type="checkbox" />
                    <span class="inline-block h-2 w-2 rounded-full" :style="{ backgroundColor: tag.color }"></span>
                    {{ tag.name }}
                  </label>
                </div>
              </div>
            </div>
            <div class="modal-footer">
              <button class="btn btn-primary" @click="handleSaveAccountEdit">保存账号</button>
            </div>
          </div>
        </div>
      </transition>

      <transition name="modal">
        <div v-if="taxonomyDialog.open" class="modal-overlay" @click.self="taxonomyDialog.open = false">
          <div class="modal-content max-w-xl">
            <div class="modal-header">
              <div class="modal-title">{{ taxonomyDialog.type === 'group' ? '分组' : '标签' }}{{ taxonomyDialog.mode === 'create' ? '新增' : '编辑' }}</div>
              <button class="btn btn-secondary btn-sm px-2 py-1" @click="taxonomyDialog.open = false">关闭</button>
            </div>
            <div class="modal-body grid gap-4">
              <label class="space-y-2">
                <span class="text-xs text-gray-500 dark:text-dark-400">名称</span>
                <input v-model="taxonomyDialog.form.name" class="input" type="text" />
              </label>
              <label class="space-y-2">
                <span class="text-xs text-gray-500 dark:text-dark-400">颜色</span>
                <div class="flex items-center gap-3">
                  <input v-model="taxonomyDialog.form.color" class="h-10 w-14 rounded-lg border border-gray-200 bg-transparent p-1 dark:border-dark-700" type="color" />
                  <div class="grid flex-1 grid-cols-6 gap-2">
                    <button
                      v-for="color in colorPresets"
                      :key="color"
                      class="h-8 rounded-lg border-2"
                      :class="taxonomyDialog.form.color === color ? 'border-gray-900 dark:border-white' : 'border-transparent'"
                      :style="{ backgroundColor: color }"
                      @click="taxonomyDialog.form.color = color"
                    ></button>
                  </div>
                </div>
              </label>
              <label class="space-y-2">
                <span class="text-xs text-gray-500 dark:text-dark-400">优先级（1-999）</span>
                <input v-model.number="taxonomyDialog.form.priority" class="input" type="number" min="1" max="999" />
              </label>
              <label v-if="taxonomyDialog.type === 'group'" class="flex items-start gap-3 rounded-2xl border border-gray-100 p-3 text-sm dark:border-dark-700">
                <input v-model="taxonomyDialog.form.locked" class="mt-1" type="checkbox" />
                <span>
                  <span class="block font-semibold text-gray-800 dark:text-dark-100">锁定分组</span>
                  <span class="mt-1 block text-xs leading-5 text-gray-500 dark:text-dark-400">
                    锁定后，该分组下邮箱禁止转移分组、删除、重新登录、重新授权；收件、Token 刷新、改标签和改旗标仍允许执行。
                  </span>
                </span>
              </label>
            </div>
            <div class="modal-footer">
              <button class="btn btn-primary" @click="saveTaxonomyDialog">保存</button>
            </div>
          </div>
        </div>
      </transition>

      <transition name="modal">
        <div v-if="confirmDialog.open" class="modal-overlay" @click.self="closeConfirmDialog">
          <div class="modal-content max-w-md">
            <div class="modal-header">
              <div class="modal-title">{{ confirmDialog.title }}</div>
              <button class="btn btn-secondary btn-sm px-2 py-1" @click="closeConfirmDialog">关闭</button>
            </div>
            <div class="modal-body">
              <p class="text-sm leading-7 text-gray-600 dark:text-dark-300">{{ confirmDialog.message }}</p>
            </div>
            <div class="modal-footer">
              <button class="btn btn-secondary" @click="closeConfirmDialog">取消</button>
              <button class="btn btn-danger" @click="confirmDialogAction">确认</button>
            </div>
          </div>
        </div>
      </transition>

      <transition name="modal">
        <div v-if="composeDialog.open" class="modal-overlay" @click.self="closeComposeModal">
          <div class="modal-content max-w-2xl">
            <div class="modal-header">
              <div class="modal-title">写邮件（Graph API）</div>
              <button class="btn btn-secondary btn-sm px-2 py-1" :disabled="composeDialog.sending" @click="closeComposeModal">
                关闭
              </button>
            </div>
            <div class="modal-body space-y-3.5">
              <div class="flex items-center justify-between rounded-xl border border-gray-200 bg-gray-50/70 px-3 py-2 text-xs dark:border-dark-700 dark:bg-dark-800/60">
                <span class="text-gray-500 dark:text-dark-400">发件账号</span>
                <span class="font-semibold text-gray-900 dark:text-white">{{ composeDialog.accountEmail }}</span>
              </div>

              <div
                v-if="composeDialog.error"
                class="rounded-xl border px-3 py-2.5 text-xs"
                :class="
                  composeDialog.errorType === 'warning'
                    ? 'border-amber-200 bg-amber-50 text-amber-800 dark:border-amber-800/60 dark:bg-amber-900/20 dark:text-amber-200'
                    : 'border-red-200 bg-red-50 text-red-700 dark:border-red-800/60 dark:bg-red-900/20 dark:text-red-300'
                "
              >
                <div>{{ composeDialog.error }}</div>
                <button
                  v-if="composeDialog.reauthRequired"
                  class="btn btn-warning btn-sm mt-2 px-2.5 py-1 text-xs"
                  @click="reauthorizeComposeAccount"
                >
                  立即 Graph 重新授权
                </button>
              </div>

              <label class="block space-y-1.5">
                <span class="text-xs text-gray-500 dark:text-dark-400">收件人（多个地址可用逗号、分号或换行分隔）</span>
                <input
                  v-model="composeDialog.recipients"
                  class="input text-sm"
                  type="text"
                  :disabled="composeDialog.sending"
                  placeholder="example@domain.com"
                />
              </label>

              <label class="block space-y-1.5">
                <span class="text-xs text-gray-500 dark:text-dark-400">抄送（可选）</span>
                <input
                  v-model="composeDialog.cc"
                  class="input text-sm"
                  type="text"
                  :disabled="composeDialog.sending"
                  placeholder="可选，多个地址以逗号分隔"
                />
              </label>

              <label class="block space-y-1.5">
                <span class="text-xs text-gray-500 dark:text-dark-400">主题</span>
                <input
                  v-model="composeDialog.subject"
                  class="input text-sm"
                  type="text"
                  :disabled="composeDialog.sending"
                  placeholder="请输入邮件主题"
                />
              </label>

              <label class="block space-y-1.5">
                <span class="text-xs text-gray-500 dark:text-dark-400">正文（纯文本）</span>
                <textarea
                  v-model="composeDialog.body"
                  class="input min-h-44 text-sm leading-6"
                  :disabled="composeDialog.sending"
                  placeholder="请输入邮件正文内容..."
                ></textarea>
              </label>

              <p class="text-[11px] text-gray-400 dark:text-dark-500">
                通过 Microsoft Graph <code class="font-mono">Mail.Send</code> 以当前账号自身身份发送，发送记录保存在已发送文件夹；如历史令牌缺少发信权限，系统会引导重新授权。
              </p>
            </div>
            <div class="modal-footer">
              <button class="btn btn-secondary" :disabled="composeDialog.sending" @click="closeComposeModal">取消</button>
              <button class="btn btn-primary" :disabled="composeDialog.sending" @click="handleSubmitComposeMail">
                <span v-if="composeDialog.sending" class="spinner h-3.5 w-3.5"></span>
                {{ composeDialog.sending ? '提交发送中...' : '发送邮件' }}
              </button>
            </div>
          </div>
        </div>
      </transition>

      <transition name="modal">
        <div v-if="importDialogOpen" class="modal-overlay" @click.self="importDialogOpen = false">
          <div class="modal-content max-w-2xl">
            <div class="modal-header">
              <div class="modal-title">导入账号</div>
              <button class="btn btn-secondary btn-sm px-2 py-1" @click="importDialogOpen = false">关闭</button>
            </div>
            <div class="modal-body space-y-4">
              <div class="tabs">
                <button class="tab" :class="{ 'tab-active': importMode === 'text' }" @click="importMode = 'text'">粘贴文本</button>
                <button class="tab" :class="{ 'tab-active': importMode === 'file' }" @click="importMode = 'file'">选择文件</button>
                <button class="tab" :class="{ 'tab-active': importMode === 'manual' }" @click="importMode = 'manual'">微软授权添加</button>
              </div>

              <label v-if="importMode !== 'manual'" class="block space-y-2">
                <span class="text-xs text-gray-500 dark:text-dark-400">导入到分组</span>
                <select v-model="importGroupName" class="input text-sm">
                  <option v-for="groupName in groupAssignmentOptions" :key="groupName" :value="groupName">
                    {{ groupName }}
                  </option>
                </select>
              </label>

              <div v-if="importMode === 'text'" class="space-y-2">
                <textarea
                  v-model="importText"
                  class="input min-h-64 font-mono text-xs"
                  placeholder="每行一个账号，例如：email || password || client_id || refresh_token"
                ></textarea>
              </div>

              <div v-else-if="importMode === 'file'" class="space-y-3">
                <button class="btn btn-secondary" @click="fileInput?.click()">选择 TXT 文件</button>
                <div class="text-sm text-gray-500 dark:text-dark-400">
                  {{ selectedImportFileName || '尚未选择文件' }}
                </div>
              </div>

              <div v-else class="space-y-4">
                <div
                  class="rounded-2xl border px-4 py-3 text-sm"
                  :class="
                    oauthSettingsReady
                      ? 'border-sky-200 bg-sky-50/80 text-sky-700 dark:border-sky-800/50 dark:bg-sky-900/10 dark:text-sky-300'
                      : 'border-amber-200 bg-amber-50/80 text-amber-700 dark:border-amber-800/50 dark:bg-amber-900/10 dark:text-amber-300'
                  "
                >
                  <div v-if="oauthSettingsReady">
                    已读取系统设置中的 Client ID 与 Redirect URI。请先填写邮箱，建议填写密码以保持账号数据完整。
                  </div>
                  <div v-else>
                    请先到系统设置中填写 Client ID 与 Redirect URI，保存后才能使用微软授权添加。
                  </div>
                </div>

                <div class="grid gap-4 md:grid-cols-2">
                  <label class="space-y-2">
                    <span class="text-xs text-gray-500 dark:text-dark-400">邮箱</span>
                    <input v-model="manualOauthForm.email" class="input" type="email" placeholder="输入待绑定的微软邮箱" />
                  </label>
                  <label class="space-y-2">
                    <span class="text-xs text-gray-500 dark:text-dark-400">密码</span>
                    <input v-model="manualOauthForm.password" class="input" type="text" placeholder="仅保存，不参与本次 OAuth 授权" />
                  </label>
                </div>

                <div class="grid gap-4 md:grid-cols-2">
                  <div class="rounded-xl border border-gray-200 bg-gray-50/70 px-3 py-3 text-xs text-gray-600 dark:border-dark-700 dark:bg-dark-800/60 dark:text-dark-300">
                    <div class="font-medium text-gray-900 dark:text-white">当前 Client ID</div>
                    <div class="mt-1 break-all">{{ dashboard?.settings.oauth_client_id || '-' }}</div>
                  </div>
                  <div class="rounded-xl border border-gray-200 bg-gray-50/70 px-3 py-3 text-xs text-gray-600 dark:border-dark-700 dark:bg-dark-800/60 dark:text-dark-300">
                    <div class="font-medium text-gray-900 dark:text-white">当前 Redirect URI</div>
                    <div class="mt-1 break-all">{{ dashboard?.settings.oauth_redirect_uri || '-' }}</div>
                  </div>
                </div>

                <div class="rounded-2xl border border-gray-200 p-4 dark:border-dark-700">
                  <div class="mb-3 flex flex-wrap items-center gap-2">
                    <button class="btn btn-primary" :disabled="manualOauthForm.running || !oauthSettingsReady" @click="startManualOauthFlow">
                      生成授权链接
                    </button>
                    <button
                      v-if="manualOauthForm.authorizeUrl"
                      class="btn btn-secondary"
                      @click="copyManualAuthorizeUrl"
                    >
                      复制授权链接
                    </button>
                  </div>
                  <div class="space-y-2 text-xs leading-6 text-gray-500 dark:text-dark-400">
                    <p>建议使用无痕窗口打开授权链接，避免微软账号 Cookie 复用导致绑定到错误邮箱。</p>
                    <p>授权后如果页面打不开是正常现象，请直接复制浏览器地址栏中的完整回调地址，粘贴到下方文本框。</p>
                    <p>系统会自动校验实际授权邮箱是否与预填邮箱一致，不一致则拒绝保存。</p>
                  </div>
                  <div v-if="manualOauthForm.authorizeUrl" class="mt-3 rounded-xl border border-sky-200 bg-sky-50/80 p-3 text-xs text-sky-700 dark:border-sky-800/50 dark:bg-sky-900/10 dark:text-sky-300">
                    <div class="font-medium">授权链接</div>
                    <div class="mt-1 break-all">{{ manualOauthForm.authorizeUrl }}</div>
                  </div>
                </div>

                <label class="space-y-2">
                  <span class="text-xs text-gray-500 dark:text-dark-400">粘贴完整回调地址</span>
                  <textarea
                    v-model="manualOauthForm.callbackUrl"
                    class="input min-h-40 font-mono text-xs"
                    placeholder="例如：http://localhost:8765/callback?code=...&state=..."
                  ></textarea>
                </label>
              </div>
            </div>
            <div class="modal-footer">
              <button class="btn btn-primary" :disabled="manualOauthForm.running" @click="submitImport">
                {{ importMode === 'manual' ? '完成添加' : '开始导入' }}
              </button>
            </div>
          </div>
        </div>
      </transition>

      <transition name="modal">
        <div v-if="batchEditDialogOpen" class="modal-overlay" @click.self="batchEditDialogOpen = false">
          <div class="modal-content max-w-xl">
            <div class="modal-header">
              <div class="modal-title">批量整理邮箱</div>
              <button class="btn btn-secondary btn-sm px-2 py-1" @click="batchEditDialogOpen = false">关闭</button>
            </div>
            <div class="modal-body space-y-4">
              <div class="rounded-2xl border border-sky-100 bg-sky-50/70 px-4 py-3 text-sm text-sky-700 dark:border-sky-800/50 dark:bg-sky-900/10 dark:text-sky-300">
                已选择 {{ checkedAccounts.length }} 个邮箱。
              </div>
              <label class="block space-y-2">
                <span class="text-xs text-gray-500 dark:text-dark-400">批量移动到分组</span>
                <select v-model="batchGroupName" class="input text-sm">
                  <option v-for="groupName in groupAssignmentOptions" :key="groupName" :value="groupName">
                    {{ groupName }}
                  </option>
                </select>
              </label>
              <div class="space-y-2">
                <div class="text-xs text-gray-500 dark:text-dark-400">批量设置标签</div>
                <div class="grid max-h-44 grid-cols-2 gap-2 overflow-y-auto rounded-2xl border border-gray-100 p-3 dark:border-dark-700">
                  <label
                    v-for="tag in customTags"
                    :key="tag.name"
                    class="flex items-center gap-2 text-sm text-gray-700 dark:text-dark-200"
                  >
                    <input v-model="batchTagNames" type="checkbox" :value="tag.name" />
                    <span class="inline-block h-2.5 w-2.5 rounded-full" :style="{ backgroundColor: tag.color }"></span>
                    <span class="truncate">{{ tag.name }}</span>
                  </label>
                  <div v-if="!customTags.length" class="col-span-2 text-sm text-gray-500">暂无标签，请先创建标签。</div>
                </div>
              </div>
            </div>
            <div class="modal-footer flex flex-wrap gap-2">
              <button class="btn btn-secondary" @click="batchEditDialogOpen = false">取消</button>
              <button class="btn btn-secondary" @click="submitBatchTags('remove')">移除所选标签</button>
              <button class="btn btn-secondary" @click="submitBatchTags('add')">添加所选标签</button>
              <button class="btn btn-primary" @click="submitBatchGroup">应用分组</button>
            </div>
          </div>
        </div>
      </transition>

      <transition name="modal">
        <div v-if="graphReauthDialog.open" class="modal-overlay" @click.self="closeGraphReauthDialog">
          <div class="modal-content max-w-xl">
            <div class="modal-header">
              <div class="modal-title">Graph 重新授权</div>
              <button class="btn btn-secondary btn-sm px-2 py-1" @click="closeGraphReauthDialog">关闭</button>
            </div>
            <div class="modal-body space-y-4">
              <div class="text-sm text-gray-600 dark:text-dark-300">
                当前账号：{{ graphReauthDialog.email || '-' }}
              </div>
              <div
                v-if="graphReauthDialog.user_code"
                class="rounded-2xl border border-gray-200 bg-gray-50 p-4 dark:border-dark-700 dark:bg-dark-800/70"
              >
                <div class="mb-3 grid gap-3 md:grid-cols-2">
                  <div class="rounded-xl border border-gray-200 bg-white px-3 py-2 dark:border-dark-700 dark:bg-dark-900/40">
                    <div class="text-[11px] text-gray-500 dark:text-dark-400">当前账号</div>
                    <div class="mt-1 break-all text-sm font-medium text-gray-900 dark:text-white">
                      {{ graphReauthDialog.email }}
                    </div>
                    <button class="mt-2 btn btn-secondary btn-sm px-2 py-1" @click="copyGraphField(graphReauthDialog.email, '账号')">复制账号</button>
                  </div>
                  <div class="rounded-xl border border-gray-200 bg-white px-3 py-2 dark:border-dark-700 dark:bg-dark-900/40">
                    <div class="text-[11px] text-gray-500 dark:text-dark-400">当前密码</div>
                    <div class="mt-1 break-all text-sm font-medium text-gray-900 dark:text-white">
                      {{ graphReauthDialog.password || '-' }}
                    </div>
                    <button class="mt-2 btn btn-secondary btn-sm px-2 py-1" @click="copyGraphField(graphReauthDialog.password, '密码')">复制密码</button>
                  </div>
                </div>
                <div class="text-xs text-gray-500 dark:text-dark-400">微软验证码</div>
                <div class="mt-1 text-2xl font-semibold tracking-[0.25em] text-gray-900 dark:text-white">
                  {{ graphReauthDialog.user_code }}
                </div>
                <div class="mt-3 text-xs text-gray-500 dark:text-dark-400 break-all">
                  {{ graphReauthDialog.verification_uri }}
                </div>
              </div>
              <div class="text-sm text-gray-600 dark:text-dark-300">
                {{ graphReauthDialog.message || '请按提示完成微软授权。' }}
              </div>
              <div class="text-xs text-gray-500 dark:text-dark-400">
                状态：{{ graphReauthStatusLabel }} · 剩余 {{ graphReauthDialog.expires_in }} 秒
              </div>
            </div>
            <div class="modal-footer">
              <button class="btn btn-secondary" @click="copyGraphField(graphReauthDialog.user_code, '验证码')">复制验证码</button>
              <a
                v-if="graphReauthDialog.verification_uri"
                class="btn btn-secondary"
                :href="graphReauthDialog.verification_uri"
                target="_blank"
                rel="noreferrer"
              >
                打开微软授权页
              </a>
              <button class="btn btn-primary" @click="pollGraphReauth(true)">立即检查结果</button>
            </div>
          </div>
        </div>
      </transition>
    </div>
  </AppLayout>
</template>

<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import {
  assignAccountGroup,
  batchAssignAccountGroup,
  batchSetAccountTags,
  completeManualOauth,
  createGroupDetailed,
  createTag,
  deleteAccounts,
  deleteGroup,
  deleteMails,
  deleteTag,
  downloadAllMailAttachments,
  downloadMailAttachment,
  exportAccounts,
  getAccountDetail,
  getBodyStatus,
  getDashboardState,
  getGraphReauthStatus,
  getProxies,
  getTokenRefreshHistory,
  importAccounts,
  loadRawMailBody,
  markMailsRead,
  openMail,
  receiveAccounts,
  reloginAccounts,
  restoreAccountBackup,
  runAccountBackup,
  runTokenRefresh,
  saveSettings,
  sendGraphMail,
  setAccountTags,
  startManualOauth,
  startGraphReauth,
  translateHtml,
  translateText,
  toggleMailStar,
  updateAccount,
  updateGroup,
  updateTag,
  updateFlag,
} from '@/api/dashboard'
import Icon from '@/components/common/Icon.vue'
import AppLayout from '@/components/layout/AppLayout.vue'
import { apiBase } from '@/config'
import { useAuthStore } from '@/stores/auth'
import { useDashboardStore } from '@/stores/dashboard'
import { useToastStore } from '@/stores/toast'
import type {
  AccountIssue,
  BodyTask,
  DashboardState,
  GroupDefinition,
  HeaderMetric,
  MailAccountSummary,
  ProxyItem,
  MailAttachment,
  MailItem,
  TagDefinition,
} from '@/types'

type GroupOption = {
  key: string
  label: string
  accountCount: number
  color: string
  priority: number
  locked: boolean
}

type TagOption = {
  key: string
  label: string
  accountCount: number
  color: string
  priority: number
}

const dashboardStore = useDashboardStore()
const dashboard = computed<DashboardState | null>({
  get: () => dashboardStore.state,
  set: (value) => {
    if (value) {
      dashboardStore.setState(value)
    } else {
      dashboardStore.reset()
    }
  },
})
const isInitialLoading = computed(() => !dashboard.value && dashboardStore.loading)
const selectedGroupKey = ref('未分组')
const selectedTagKey = ref('')
const selectedAccountEmail = ref<string | null>(null)
const selectedMailKey = ref('')
const selectedMailDetail = ref<MailItem | null>(null)
const selectedBodyTask = ref<BodyTask | null>(null)
const openingMail = ref(false)
let mailOpenSeq = 0
const checkedMailKeys = ref<string[]>([])
const downloadingAttachmentId = ref('')
const downloadingAllAttachments = ref(false)
const deletingMails = ref(false)
const markingMailsRead = ref(false)
const composeDialog = ref({
  open: false,
  accountEmail: '',
  recipients: '',
  cc: '',
  subject: '',
  body: '',
  sending: false,
  error: '',
  errorType: 'error' as 'error' | 'warning',
  reauthRequired: false,
})
const translatedMailBody = ref('')
const showingTranslatedBody = ref(false)
const translatedMailHtml = ref('')
const showingTranslatedHtml = ref(false)
const translatingBody = ref(false)
const showingRawBody = ref(false)
const loadingRawBody = ref(false)
const allowRemoteImages = ref(false)
const availableProxies = ref<ProxyItem[]>([])
const authStore = useAuthStore()
const taxonomyPaneWidth = ref(142)
const checkedAccounts = ref<string[]>([])
const fileInput = ref<HTMLInputElement | null>(null)
const restoreBackupInput = ref<HTMLInputElement | null>(null)
const toastStore = useToastStore()
const detailDialog = ref<{ title: string; body: string } | null>(null)
const groupSectionOpen = ref(true)
const tagSectionOpen = ref(true)
const taskCenterOpen = ref(false)
const taskSettingsDirty = ref(false)
const editAccountOpen = ref(false)
const importDialogOpen = ref(false)
const importMode = ref<'text' | 'file' | 'manual'>('text')
const importText = ref('')
const importGroupName = ref('未分组')
const selectedImportFile = ref<File | null>(null)
const selectedImportFileName = ref('')
const batchEditDialogOpen = ref(false)
const batchGroupName = ref('未分组')
const batchTagNames = ref<string[]>([])
const manualOauthForm = ref({
  email: '',
  password: '',
  sessionId: '',
  authorizeUrl: '',
  callbackUrl: '',
  clientId: '',
  redirectUri: '',
  expiresIn: 0,
  running: false,
})
const graphReauthDialog = ref({
  open: false,
  email: '',
  session_id: '',
  user_code: '',
  verification_uri: '',
  expires_in: 0,
  interval: 5,
  status: 'pending',
  message: '',
  password: '',
})
const accountPage = ref(1)
const mailPage = ref(1)
const accountPageSize = ref(10)
const mailPageSize = ref(10)
const accountListRef = ref<HTMLElement | null>(null)
const mailListRef = ref<HTMLElement | null>(null)
const contextSubmenuOpen = ref(false)
const contextMenu = ref({
  visible: false,
  x: 0,
  y: 0,
  kind: 'account' as 'account' | 'group' | 'tag',
  email: '',
  name: '',
  submenu_side: 'right' as 'right' | 'left',
})
const searchTerm = ref('')
const colorPresets = [
  '#D6EAF8',
  '#BFDBFE',
  '#93C5FD',
  '#60A5FA',
  '#38BDF8',
  '#22D3EE',
  '#34D399',
  '#A3E635',
  '#FACC15',
  '#FB923C',
  '#F87171',
  '#C084FC',
]
const tokenRefreshHistory = ref<
  Array<{
    id: number
    created_at: string
    trigger_source: string
    payload: Record<string, any>
  }>
>([])
const taskSettings = ref({
  token_refresh_enabled: false,
  token_refresh_interval_minutes: 360,
  token_refresh_mode: 'expiry' as 'expiry' | 'interval',
  token_refresh_window_days: 7,
  token_refresh_include_unknown_expiry: true,
  auto_receive_enabled: false,
  auto_receive_interval_minutes: 30,
  backup_enabled: false,
  backup_interval_minutes: 1440,
  backup_directory: 'backups',
  backup_keep_count: 10,
})
const editAccountForm = ref({
  original_email: '',
  email: '',
  password: '',
  auth_code_or_client_id: '',
  token: '',
  imap_host: 'imap-mail.outlook.com',
  imap_port: 993,
  group_name: '未分组',
  flag_color: '',
  tags: [] as string[],
  note: '',
  proxy_id: null as number | null,
})
const accountMetaPopover = ref<{
  visible: boolean
  x: number
  y: number
  account: MailAccountSummary | null
}>({
  visible: false,
  x: 0,
  y: 0,
  account: null,
})
const taxonomyDialog = ref({
  open: false,
  type: 'group' as 'group' | 'tag',
  mode: 'create' as 'create' | 'edit',
  original_name: '',
  form: {
    name: '',
    color: '#D6EAF8',
    priority: 100,
    locked: false,
  },
})
const confirmDialog = ref({
  open: false,
  title: '',
  message: '',
})
let pendingConfirmAction: null | (() => Promise<void> | void) = null

const flagOptions = [
  { label: '红旗', color: '#EF4444' },
  { label: '橙旗', color: '#F97316' },
  { label: '黄旗', color: '#EAB308' },
  { label: '绿旗', color: '#22C55E' },
  { label: '蓝旗', color: '#3B82F6' },
  { label: '紫旗', color: '#A855F7' },
  { label: '清除旗子', color: '' },
]

let refreshTimer: number | null = null
let refreshingState = false
let handleVisibilityChange: (() => void) | null = null
let sseAbortController: AbortController | null = null
let sseReconnectTimer: number | null = null
let sseDebounceTimer: number | null = null
let sseConnected = false
let bodyTimer: number | null = null
let graphReauthTimer: number | null = null
let accountMetaPopoverTimer: number | null = null
let accountResizeObserver: ResizeObserver | null = null
let mailResizeObserver: ResizeObserver | null = null
let handleWindowResize: (() => void) | null = null
let pageSizingFrame: number | null = null
let taxonomyResizeCleanup: (() => void) | null = null

const allAccounts = computed(() => dashboard.value?.accounts || [])
const allMails = computed(() => dashboard.value?.mails || [])
const customGroups = computed<GroupDefinition[]>(() => dashboard.value?.settings.custom_groups || [])
const customTags = computed<TagDefinition[]>(() => dashboard.value?.settings.custom_tags || [])
const oauthSettingsReady = computed(() => {
  const settings = dashboard.value?.settings
  return Boolean(settings?.oauth_client_id?.trim() && settings?.oauth_redirect_uri?.trim())
})

const groupOptions = computed<GroupOption[]>(() => {
  const options: GroupOption[] = []
  const accounts = allAccounts.value
  const groupDefs: GroupDefinition[] = [
    { name: '未分组', color: '#D6EAF8', priority: 1000, locked: false },
    ...customGroups.value,
  ]

  options.push({
    key: '__all__',
    label: '全部',
    accountCount: accounts.length,
    color: '#CBD5E1',
    priority: 2000,
    locked: false,
  })

  groupDefs.forEach((groupDef) => {
    const accountsInGroup = accounts.filter((account) => (account.group_name || '未分组') === groupDef.name)
    options.push({
      key: groupDef.name,
      label: groupDef.name,
      accountCount: accountsInGroup.length,
      color: groupDef.color,
      priority: groupDef.priority,
      locked: groupDef.locked,
    })
  })

  const starredMails = allMails.value.filter((mail) => mail.is_starred)
  options.push({
    key: '__starred__',
    label: '星标',
    accountCount: new Set(starredMails.map((mail) => mail.account_email)).size,
    color: '#FBBF24',
    priority: 1500,
    locked: false,
  })

  return options
})

const tagOptions = computed<TagOption[]>(() =>
  [
    {
      key: '__untagged__',
      label: '无标签',
      accountCount: allAccounts.value.filter((account) => account.tags.length === 0).length,
      color: '#CBD5E1',
      priority: 1000,
    },
    ...customTags.value.map((tagDef) => ({
      key: tagDef.name,
      label: tagDef.name,
      accountCount: allAccounts.value.filter((account) => account.tags.includes(tagDef.name)).length,
      color: tagDef.color,
      priority: tagDef.priority,
    })),
  ],
)

const selectedGroupLabel = computed(
  () => groupOptions.value.find((group) => group.key === selectedGroupKey.value)?.label || '未分组',
)

const starredAccountEmails = computed(() => {
  return new Set(allMails.value.filter((mail) => mail.is_starred).map((mail) => mail.account_email))
})

function normalizeSearchValue(value: unknown) {
  return String(value || '').toLowerCase()
}

function mailMatchesQuery(mail: MailItem, query: string) {
  if (!query) return true
  const codeText = (mail.verification_codes || [])
    .map((item) => [item.code, item.context, item.matched_rule, item.from].filter(Boolean).join(' '))
    .join(' ')
  return [
    mail.account_email,
    mail.folder,
    mail.subject,
    mail.from_text,
    mail.body_preview,
    mail.body_text,
    mail.body_html,
    codeText,
  ].some((value) => normalizeSearchValue(value).includes(query))
}

function accountMatchesQuery(account: MailAccountSummary, query: string) {
  if (!query) return true
  return [
    account.email,
    account.group_name,
    account.status,
    account.auth_method,
    account.note,
    account.tags.join(' '),
    account.last_error_summary,
  ].some((value) => normalizeSearchValue(value).includes(query))
}

const taxonomyAccounts = computed(() => {
  let accounts = allAccounts.value
  if (selectedGroupKey.value === '__starred__') {
    accounts = accounts.filter((account) => starredAccountEmails.value.has(account.email))
  } else if (selectedGroupKey.value !== '__all__') {
    accounts = accounts.filter(
      (account) => (account.group_name || '未分组') === selectedGroupKey.value,
    )
  }
  if (selectedTagKey.value) {
    accounts =
      selectedTagKey.value === '__untagged__'
        ? accounts.filter((account) => account.tags.length === 0)
        : accounts.filter((account) => account.tags.includes(selectedTagKey.value))
  }
  return accounts
})

const taxonomyMails = computed(() => {
  let mails = allMails.value
  if (selectedGroupKey.value === '__starred__') {
    mails = mails.filter((mail) => mail.is_starred)
  }
  const allowedEmails = new Set(taxonomyAccounts.value.map((account) => account.email))
  mails = mails.filter((mail) => allowedEmails.has(mail.account_email))
  if (selectedAccountEmail.value) {
    mails = mails.filter((mail) => mail.account_email === selectedAccountEmail.value)
  }
  return mails
})

const visibleAccountsAll = computed(() => {
  let accounts = taxonomyAccounts.value
  const query = searchTerm.value.trim().toLowerCase()
  if (query) {
    const matchedMailAccounts = new Set(
      taxonomyMails.value.filter((mail) => mailMatchesQuery(mail, query)).map((mail) => mail.account_email),
    )
    accounts = accounts.filter((account) => accountMatchesQuery(account, query) || matchedMailAccounts.has(account.email))
  }
  return accounts
})

const visibleMailsAll = computed(() => {
  let mails = taxonomyMails.value
  const query = searchTerm.value.trim().toLowerCase()
  if (query) {
    mails = mails.filter((mail) => mailMatchesQuery(mail, query))
  }
  return mails
})

const totalAccountPages = computed(() =>
  Math.max(1, Math.ceil(visibleAccountsAll.value.length / accountPageSize.value)),
)
const totalMailPages = computed(() => Math.max(1, Math.ceil(visibleMailsAll.value.length / mailPageSize.value)))

const paginatedAccounts = computed(() => {
  const start = (accountPage.value - 1) * accountPageSize.value
  return visibleAccountsAll.value.slice(start, start + accountPageSize.value)
})

const paginatedMails = computed(() => {
  const start = (mailPage.value - 1) * mailPageSize.value
  return visibleMailsAll.value.slice(start, start + mailPageSize.value)
})

const groupedMails = computed(() => {
  const mails = paginatedMails.value
  const today = new Intl.DateTimeFormat('en-CA', {
    timeZone: 'Asia/Shanghai',
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
  }).format(new Date())
  const groups = [
    { label: '今日', items: [] as MailItem[] },
    { label: '更早（7天内）', items: [] as MailItem[] },
    { label: '7天以前', items: [] as MailItem[] },
  ]

  mails.forEach((mail) => {
    const dateValue = new Date(mail.date_value)
    if (mail.date_text.startsWith(today)) {
      groups[0].items.push(mail)
      return
    }
    if (Date.now() - dateValue.getTime() <= 7 * 24 * 60 * 60 * 1000) {
      groups[1].items.push(mail)
      return
    }
    groups[2].items.push(mail)
  })

  return groups.filter((group) => group.items.length > 0)
})

function extractEmailAddress(value: string) {
  const angleMatch = value.match(/<([^<>@\s]+@[^<>\s]+)>/)
  if (angleMatch) return angleMatch[1]
  const plainMatch = value.match(/[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}/i)
  return plainMatch?.[0] || value
}

function formatCompactDate(value: string, fallback = '') {
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return fallback
  const pad = (num: number) => String(num).padStart(2, '0')
  return `${pad(date.getHours())}:${pad(date.getMinutes())}:${pad(date.getSeconds())} - ${pad(date.getDate())}.${pad(date.getMonth() + 1)}.${date.getFullYear()}`
}

function compactMailMeta(mail: MailItem) {
  return `${mail.folder} | ${extractEmailAddress(mail.from_text)} | ${formatCompactDate(mail.date_value, mail.date_text)}`
}

const nonSuccessAccounts = computed<AccountIssue[]>(() =>
  allAccounts.value
    .filter((account) => account.status !== '登录成功')
    .map((account) => ({
      email: account.email,
      status: account.status,
      last_error_summary: account.last_error_summary,
      last_error: account.last_error,
    })),
)

const queueDetails = computed(() => dashboard.value?.overview.queue || null)
const hasActiveQueue = computed(() => {
  const q = queueDetails.value
  if (
    q &&
    (q.login_busy_email ||
      q.receive_busy_email ||
      q.pending_login_emails.length > 0 ||
      q.pending_receive_emails.length > 0)
  ) {
    return true
  }
  return allAccounts.value.some((item) => item.status === '收信中' || item.status === '登录中')
})
const showBodyTaskBar = computed(() => {
  const state = selectedBodyTask.value?.state
  return state === 'queued' || state === 'downloading' || state === 'error'
})
const isMailBodyLoading = computed(() => {
  if (!selectedMailKey.value) return false
  if (openingMail.value) return true
  const state = selectedBodyTask.value?.state
  if ((state === 'queued' || state === 'downloading') && !selectedMailDetail.value?.body_text) {
    return true
  }
  return false
})
const allPageMailsChecked = computed(() => {
  const items = paginatedMails.value
  return items.length > 0 && items.every((item) => checkedMailKeys.value.includes(item.local_key))
})

const headerMetrics = computed<HeaderMetric[]>(() => [
  {
    icon: 'mail',
    label: '邮箱',
    value: isInitialLoading.value ? '...' : (dashboard.value?.overview.total_accounts ?? 0),
  },
  {
    key: 'success',
    icon: 'shield',
    label: '成功',
    value: isInitialLoading.value ? '...' : (dashboard.value?.overview.success_accounts ?? 0),
    clickable: true,
  },
  {
    icon: 'inbox',
    label: '未读',
    value: isInitialLoading.value ? '...' : (dashboard.value?.overview.unread_mails ?? 0),
  },
  {
    key: 'queue',
    icon: 'refresh',
    label: '队列',
    value: isInitialLoading.value ? '...' : `${dashboard.value?.overview.queue.percent ?? 0}%`,
    clickable: true,
  },
])

const hasSelection = computed(() => checkedAccounts.value.length > 0)
const allChecked = computed(() => {
  const accounts = visibleAccountsAll.value
  return accounts.length > 0 && checkedAccounts.value.length === accounts.length
})

const selectedAccount = computed(() =>
  allAccounts.value.find((item) => item.email === selectedAccountEmail.value) || null,
)

const groupAssignmentOptions = computed(() => ['未分组', ...customGroups.value.map((item) => item.name)])

const bodyProgress = computed(() => {
  const task = selectedBodyTask.value
  if (!task) return 0
  if (task.state === 'done') return 100
  if (task.total <= 0) return task.state === 'queued' ? 5 : 0
  return Math.min(100, Math.round((task.downloaded / task.total) * 100))
})

const bodyStatusText = computed(() => {
  const task = selectedBodyTask.value
  if (!selectedMailKey.value) return '等待选择邮件'
  if (!task) return '等待任务'
  if (task.state === 'downloading' && task.total > 0) {
    return `正在下载正文: ${(task.downloaded / 1024).toFixed(1)}/${(task.total / 1024).toFixed(1)} KB · ${task.speed_kb_s.toFixed(1)} KB/s`
  }
  if (task.state === 'queued') return '等待下载正文...'
  if (task.state === 'error') return `正文下载失败: ${task.status}`
  if (task.state === 'done') return '正文已缓存'
  return task.status || '等待任务'
})

const displayedMailBody = computed(() => {
  if (!selectedMailDetail.value) return ''
  if (showingTranslatedBody.value && translatedMailBody.value) {
    return translatedMailBody.value
  }
  return selectedMailDetail.value.body_text || '(正文为空)'
})

const hasBlockedRemoteImages = computed(() => {
  const html = selectedMailDetail.value?.body_html || ''
  return html.includes('data-easymail-img-src=') || html.includes('data-src=')
})

const displayedRawHtml = computed(() => {
  const sourceHtml =
    showingTranslatedHtml.value && translatedMailHtml.value
      ? translatedMailHtml.value
      : selectedMailDetail.value?.body_html || '<p>原始正文为空</p>'
  const hydrated = allowRemoteImages.value
    ? sourceHtml.replace(
        /<span class="mail-image-placeholder" (?:data-easymail-img-src|data-src)="([^"]*)">远程图片已拦截<\/span>/g,
        '<img src="$1" alt="remote image" referrerpolicy="no-referrer" />',
      )
    : sourceHtml
  const cspPolicy = allowRemoteImages.value
    ? "default-src 'none'; img-src https: http: data:; style-src 'unsafe-inline';"
    : "default-src 'none'; img-src data:; style-src 'unsafe-inline';"
  return `<!doctype html>
<html>
<head>
  <meta charset="utf-8" />
  <meta http-equiv="Content-Security-Policy" content="${cspPolicy}" />
  <base target="_blank" />
  <style>
    html, body { margin: 0; padding: 0; background: transparent; color: #334155; font: 13px/1.65 sans-serif; overflow-wrap: anywhere; }
    table { max-width: 100%; border-collapse: collapse; }
    img { max-width: 100%; height: auto; }
    a { color: #0284c7; }
    .mail-image-placeholder { display: block; min-height: 88px; margin: 8px 0; border: 1px dashed #67e8f9; border-radius: 14px; background: #ecfeff; color: #0891b2; text-align: center; line-height: 88px; font-weight: 600; }
  </style>
</head>
<body>${hydrated}</body>
</html>`
})

const graphReauthStatusLabel = computed(() => {
  if (graphReauthDialog.value.status === 'completed') return '已完成'
  if (graphReauthDialog.value.status === 'failed') return '失败'
  if (graphReauthDialog.value.status === 'expired') return '已过期'
  return '等待授权'
})

watch(
  () => groupOptions.value.map((group) => group.key),
  (keys) => {
    if (!keys.includes(selectedGroupKey.value)) {
      selectedGroupKey.value = '未分组'
    }
  },
  { immediate: true },
)

watch(
  visibleAccountsAll,
  (accounts) => {
    if (selectedAccountEmail.value && !accounts.some((account) => account.email === selectedAccountEmail.value)) {
      selectedAccountEmail.value = null
    }
    checkedAccounts.value = checkedAccounts.value.filter((email) =>
      accounts.some((account) => account.email === email),
    )
  },
  { immediate: true },
)

watch(
  visibleMailsAll,
  (mails) => {
    if (selectedMailKey.value && !mails.some((mail) => mail.local_key === selectedMailKey.value)) {
      selectedMailKey.value = ''
      selectedMailDetail.value = null
      selectedBodyTask.value = null
      stopBodyPolling()
    }
  },
  { immediate: true },
)

watch([selectedGroupKey, selectedTagKey], () => {
  accountPage.value = 1
  mailPage.value = 1
})

watch(selectedAccountEmail, () => {
  mailPage.value = 1
})

watch(
  taskSettings,
  () => {
    if (taskCenterOpen.value) {
      taskSettingsDirty.value = true
    }
  },
  { deep: true },
)

watch(totalAccountPages, (value) => {
  if (accountPage.value > value) {
    accountPage.value = value
  }
})

watch(totalMailPages, (value) => {
  if (mailPage.value > value) {
    mailPage.value = value
  }
})

watch(
  [paginatedAccounts, visibleAccountsAll],
  async () => {
    await nextTick()
    scheduleAutoPageSizing()
  },
  { deep: true },
)

function scheduleEventRefresh() {
  if (sseDebounceTimer) return
  sseDebounceTimer = window.setTimeout(() => {
    sseDebounceTimer = null
    refreshState(true)
  }, 180)
}

function stopEventStream() {
  sseConnected = false
  if (sseReconnectTimer) {
    window.clearTimeout(sseReconnectTimer)
    sseReconnectTimer = null
  }
  if (sseDebounceTimer) {
    window.clearTimeout(sseDebounceTimer)
    sseDebounceTimer = null
  }
  if (sseAbortController) {
    sseAbortController.abort()
    sseAbortController = null
  }
}

async function startEventStream() {
  stopEventStream()
  if (document.hidden || !authStore.isAuthenticated) return
  const controller = new AbortController()
  sseAbortController = controller
  try {
    const response = await fetch(`${apiBase}/events`, {
      method: 'GET',
      credentials: 'include',
      headers: {
        Accept: 'text/event-stream',
      },
      signal: controller.signal,
    })
    if (!response.ok || !response.body) {
      throw new Error(`SSE status ${response.status}`)
    }
    sseConnected = true
    const reader = response.body.getReader()
    const decoder = new TextDecoder()
    let buffer = ''
    while (true) {
      const { done, value } = await reader.read()
      if (done) break
      buffer += decoder.decode(value, { stream: true })
      const lines = buffer.split('\n')
      buffer = lines.pop() || ''
      for (const line of lines) {
        if (!line.startsWith('data:')) continue
        const raw = line.slice(5).trim()
        if (!raw) continue
        try {
          const event = JSON.parse(raw)
          if (event?.type && event.type !== 'connected') {
            scheduleEventRefresh()
          }
        } catch {
          // Ignore malformed event payloads.
        }
      }
    }
  } catch {
    // Reconnect silently unless aborted by unmount/visibility change.
  } finally {
    sseConnected = false
    if (sseAbortController === controller && !controller.signal.aborted && !document.hidden) {
      sseReconnectTimer = window.setTimeout(() => {
        startEventStream()
      }, 3000)
    }
  }
}

let pollTickCount = 0

onMounted(async () => {
  const storedTaxonomyWidth = Number(localStorage.getItem('easymail-taxonomy-width') || '136')
  taxonomyPaneWidth.value = Math.min(220, Math.max(118, storedTaxonomyWidth || 136))
  await refreshState(Boolean(dashboard.value))
  startEventStream()
  refreshTimer = window.setInterval(() => {
    if (document.hidden) return
    pollTickCount += 1
    // Always poll fast (1.5s) while queue/receive/login is active, even if SSE proxy buffers
    if (hasActiveQueue.value) {
      refreshState(true)
      return
    }
    if (!sseConnected && pollTickCount % 3 === 0) {
      refreshState(true)
      return
    }
    if (sseConnected && pollTickCount % 10 === 0) {
      refreshState(true)
    }
  }, 1500)
  handleVisibilityChange = () => {
    if (document.hidden) {
      stopEventStream()
    } else {
      refreshState(true)
      startEventStream()
    }
  }
  document.addEventListener('visibilitychange', handleVisibilityChange)
  document.addEventListener('click', closeContextMenu)
  setupAutoPageSizing()
})

onBeforeUnmount(() => {
  if (refreshTimer) window.clearInterval(refreshTimer)
  stopEventStream()
  stopBodyPolling()
  stopGraphReauthPolling()
  if (pageSizingFrame) window.cancelAnimationFrame(pageSizingFrame)
  cancelCloseAccountMetaPopover()
  if (handleVisibilityChange) {
    document.removeEventListener('visibilitychange', handleVisibilityChange)
  }
  document.removeEventListener('click', closeContextMenu)
  accountResizeObserver?.disconnect()
  mailResizeObserver?.disconnect()
  if (handleWindowResize) {
    window.removeEventListener('resize', handleWindowResize)
  }
  taxonomyResizeCleanup?.()
})

function computePageSize(containerHeight: number, rowHeight: number, minimum = 4) {
  return Math.max(minimum, Math.floor(containerHeight / rowHeight))
}

function computeAccountPageSizeFromRows(container: HTMLElement) {
  const rows = Array.from(container.querySelectorAll<HTMLElement>('.account-row'))
  if (!rows.length) {
    return computePageSize(container.clientHeight - 4, 54, 6)
  }
  const firstRow = rows[0]
  const rowStyle = window.getComputedStyle(firstRow)
  const marginBottom = Number.parseFloat(rowStyle.marginBottom || '0') || 0
  const rowHeight = Math.max(1, firstRow.offsetHeight + marginBottom)
  return computePageSize(container.clientHeight - 4, rowHeight, 1)
}

function scheduleAutoPageSizing() {
  if (pageSizingFrame) {
    window.cancelAnimationFrame(pageSizingFrame)
  }
  pageSizingFrame = window.requestAnimationFrame(() => {
    pageSizingFrame = null
    if (accountListRef.value) {
      accountPageSize.value = computeAccountPageSizeFromRows(accountListRef.value)
    }
    if (mailListRef.value) {
      mailPageSize.value = computePageSize(mailListRef.value.clientHeight - 16, 56, 6)
    }
  })
}

function setupAutoPageSizing() {
  const refreshSizes = () => {
    scheduleAutoPageSizing()
  }

  refreshSizes()
  accountResizeObserver = new ResizeObserver(refreshSizes)
  mailResizeObserver = new ResizeObserver(refreshSizes)
  if (accountListRef.value) accountResizeObserver.observe(accountListRef.value)
  if (mailListRef.value) mailResizeObserver.observe(mailListRef.value)
  handleWindowResize = refreshSizes
  window.addEventListener('resize', handleWindowResize)
}

async function refreshState(silent = false) {
  if (silent && refreshingState) return
  refreshingState = true
  if (!dashboard.value) {
    dashboardStore.loading = true
  }
  try {
    const response = await getDashboardState()
    dashboard.value = response.data
    if (!taskCenterOpen.value || !taskSettingsDirty.value) {
      taskSettings.value = {
        token_refresh_enabled: response.data.settings.token_refresh_enabled,
        token_refresh_interval_minutes: response.data.settings.token_refresh_interval_minutes,
        token_refresh_mode: response.data.settings.token_refresh_mode || 'expiry',
        token_refresh_window_days: response.data.settings.token_refresh_window_days || 7,
        token_refresh_include_unknown_expiry: response.data.settings.token_refresh_include_unknown_expiry ?? true,
        auto_receive_enabled: response.data.settings.auto_receive_enabled,
        auto_receive_interval_minutes: response.data.settings.auto_receive_interval_minutes,
        backup_enabled: response.data.settings.backup_enabled,
        backup_interval_minutes: response.data.settings.backup_interval_minutes,
        backup_directory: response.data.settings.backup_directory,
        backup_keep_count: response.data.settings.backup_keep_count,
      }
    }
    const existingMailKeySet = new Set(response.data.mails.map((item) => item.local_key))
    if (checkedMailKeys.value.length > 0) {
      checkedMailKeys.value = checkedMailKeys.value.filter((key) => existingMailKeySet.has(key))
    }
    if (selectedMailKey.value && !openingMail.value) {
      const current = response.data.mails.find((item) => item.local_key === selectedMailKey.value)
      if (current) {
        const sameSelected = selectedMailDetail.value?.local_key === current.local_key
        selectedMailDetail.value = {
          ...current,
          body_text: (sameSelected && selectedMailDetail.value?.body_text) || current.body_text,
          body_html: (sameSelected && selectedMailDetail.value?.body_html) || current.body_html,
          attachments:
            (sameSelected && selectedMailDetail.value?.attachments?.length
              ? selectedMailDetail.value.attachments
              : current.attachments) || [],
        }
      }
    }
  } catch (error: any) {
    if (!silent) {
      showError(error?.response?.data?.detail || '加载后台数据失败')
    }
  } finally {
    dashboardStore.loading = false
    refreshingState = false
  }
}

function showSuccess(message: string) {
  toastStore.push(message, 'success')
}

function showError(message: string) {
  toastStore.push(message, 'error')
}

function startTaxonomyResize(event: MouseEvent) {
  const startX = event.clientX
  const startWidth = taxonomyPaneWidth.value
  taxonomyResizeCleanup?.()

  const handleMove = (moveEvent: MouseEvent) => {
    taxonomyPaneWidth.value = Math.min(240, Math.max(118, startWidth + moveEvent.clientX - startX))
  }
  const handleUp = () => {
    localStorage.setItem('easymail-taxonomy-width', String(Math.round(taxonomyPaneWidth.value)))
    window.removeEventListener('mousemove', handleMove)
    window.removeEventListener('mouseup', handleUp)
    taxonomyResizeCleanup = null
  }
  taxonomyResizeCleanup = handleUp
  window.addEventListener('mousemove', handleMove)
  window.addEventListener('mouseup', handleUp)
}

function openConfirmDialog(title: string, message: string, action: () => Promise<void> | void) {
  confirmDialog.value = { open: true, title, message }
  pendingConfirmAction = action
}

function closeConfirmDialog() {
  confirmDialog.value.open = false
  pendingConfirmAction = null
}

async function confirmDialogAction() {
  const action = pendingConfirmAction
  closeConfirmDialog()
  if (action) {
    await action()
  }
}

function tagColor(tagName: string) {
  return customTags.value.find((item) => item.name === tagName)?.color || '#BFDBFE'
}

function tagPillStyle(tagName: string) {
  const color = tagColor(tagName)
  return {
    backgroundColor: `${color}22`,
    color: '#334155',
    border: `1px solid ${color}55`,
  }
}

function visibleAccountTags(account: MailAccountSummary) {
  return account.tags.slice(0, 2)
}

function openAccountMetaPopover(event: MouseEvent, account: MailAccountSummary) {
  cancelCloseAccountMetaPopover()
  const width = 320
  const height = account.note ? 220 : 150
  const x = Math.min(window.innerWidth - width - 12, event.clientX + 12)
  const y = Math.min(window.innerHeight - height - 12, Math.max(12, event.clientY - 16))
  accountMetaPopover.value = {
    visible: true,
    x: Math.max(12, x),
    y: Math.max(12, y),
    account,
  }
}

function scheduleCloseAccountMetaPopover() {
  cancelCloseAccountMetaPopover()
  accountMetaPopoverTimer = window.setTimeout(() => {
    closeAccountMetaPopover()
  }, 120)
}

function cancelCloseAccountMetaPopover() {
  if (accountMetaPopoverTimer) {
    window.clearTimeout(accountMetaPopoverTimer)
    accountMetaPopoverTimer = null
  }
}

function closeAccountMetaPopover() {
  cancelCloseAccountMetaPopover()
  accountMetaPopover.value.visible = false
  accountMetaPopover.value.account = null
}

function accountHasTag(email: string, tagName: string) {
  return allAccounts.value.find((item) => item.email === email)?.tags.includes(tagName) || false
}

function folderBadgeClass(folderName: string) {
  if (folderName === '收件箱') return 'badge-primary'
  if (folderName === '垃圾邮件') return 'badge-warning'
  if (folderName === '已删除') return 'badge-gray'
  return 'badge-gray'
}

function formatErrorDetail(errorText: string) {
  if (!errorText) return '暂无错误详情'
  return errorText.replaceAll('；', '\n').replaceAll('\\n', '\n')
}

function handleShowAccountDetail(account: AccountIssue) {
  detailDialog.value = {
    title: `${account.email} · ${account.status}`,
    body: formatErrorDetail(account.last_error || account.last_error_summary),
  }
}

function openAccountDetail(account: MailAccountSummary) {
  handleShowAccountDetail({
    email: account.email,
    status: account.status,
    last_error_summary: account.last_error_summary,
    last_error: account.last_error,
  })
}

function triggerImport() {
  importDialogOpen.value = true
  importMode.value = 'text'
  importText.value = ''
  importGroupName.value = '未分组'
  selectedImportFile.value = null
  selectedImportFileName.value = ''
  manualOauthForm.value = {
    email: '',
    password: '',
    sessionId: '',
    authorizeUrl: '',
    callbackUrl: '',
    clientId: '',
    redirectUri: '',
    expiresIn: 0,
    running: false,
  }
}

function stopGraphReauthPolling() {
  if (graphReauthTimer) {
    window.clearInterval(graphReauthTimer)
    graphReauthTimer = null
  }
}

function closeGraphReauthDialog() {
  graphReauthDialog.value.open = false
  stopGraphReauthPolling()
}

async function copyGraphField(value: string, label: string) {
  if (!value) return
  try {
    await navigator.clipboard.writeText(value)
    showSuccess(`已复制${label}: ${value}`)
  } catch {
    showError(`复制${label}失败`)
  }
}

async function startGraphReauthForEmail(email: string) {
  if (!email) return
  try {
    const response = await startGraphReauth(email)
    graphReauthDialog.value = {
      open: true,
      email: response.data.email,
      session_id: response.data.session_id,
      user_code: response.data.user_code,
      verification_uri: response.data.verification_uri,
      expires_in: response.data.expires_in,
      interval: response.data.interval,
      status: response.data.status,
      message: response.data.message,
      password: response.data.password,
    }
    stopGraphReauthPolling()
    graphReauthTimer = window.setInterval(() => {
      pollGraphReauth()
    }, Math.max(3000, response.data.interval * 1000))
  } catch (error: any) {
    showError(error?.response?.data?.detail || 'Graph 重新授权启动失败')
  }
}

async function openGraphReauthFromMenu() {
  const email = contextMenu.value.email
  closeContextMenu()
  await startGraphReauthForEmail(email)
}

async function pollGraphReauth(manual = false) {
  const sessionId = graphReauthDialog.value.session_id
  if (!sessionId) return
  try {
    const response = await getGraphReauthStatus(sessionId)
    graphReauthDialog.value = {
      ...graphReauthDialog.value,
      ...response.data,
      open: true,
    }
    if (response.data.status === 'completed') {
      stopGraphReauthPolling()
      showSuccess(response.data.message || 'Graph 重新授权成功')
      await refreshState(true)
      return
    }
    if (response.data.status === 'failed' || response.data.status === 'expired') {
      stopGraphReauthPolling()
      showError(response.data.message || 'Graph 重新授权失败')
      return
    }
    if (manual) {
      showSuccess(response.data.message || '授权尚未完成，请继续在微软页面操作')
    }
  } catch (error: any) {
    if (manual) {
      showError(error?.response?.data?.detail || 'Graph 授权状态检查失败')
    }
  }
}

async function loadTokenRefreshHistory() {
  try {
    const response = await getTokenRefreshHistory()
    tokenRefreshHistory.value = response.data.items
  } catch (error: any) {
    showError(error?.response?.data?.detail || '加载刷新历史失败')
  }
}

async function saveTaskCenterSettings() {
  if (!dashboard.value) return
  try {
    const response = await saveSettings({
      ...dashboard.value.settings,
      ...taskSettings.value,
    })
    dashboard.value.settings = response.data
    taskSettings.value = {
      token_refresh_enabled: response.data.token_refresh_enabled,
      token_refresh_interval_minutes: response.data.token_refresh_interval_minutes,
      token_refresh_mode: response.data.token_refresh_mode || 'expiry',
      token_refresh_window_days: response.data.token_refresh_window_days || 7,
      token_refresh_include_unknown_expiry: response.data.token_refresh_include_unknown_expiry ?? true,
      auto_receive_enabled: response.data.auto_receive_enabled,
      auto_receive_interval_minutes: response.data.auto_receive_interval_minutes,
      backup_enabled: response.data.backup_enabled,
      backup_interval_minutes: response.data.backup_interval_minutes,
      backup_directory: response.data.backup_directory,
      backup_keep_count: response.data.backup_keep_count,
    }
    taskSettingsDirty.value = false
    showSuccess(response.message)
  } catch (error: any) {
    showError(error?.response?.data?.detail || '保存任务设置失败')
  }
}

async function handleRunTokenRefresh(onlyExpiring = false) {
  try {
    const response = await runTokenRefresh(onlyExpiring)
    showSuccess(response.message)
    await loadTokenRefreshHistory()
    await refreshState(true)
  } catch (error: any) {
    showError(error?.response?.data?.detail || 'Token 刷新失败')
  }
}

async function handleRunBackup() {
  try {
    const response = await runAccountBackup()
    showSuccess(`${response.message}：${response.data.path}`)
  } catch (error: any) {
    showError(error?.response?.data?.detail || '账号备份失败')
  }
}

async function handleRestoreBackupFile(event: Event) {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  input.value = ''
  if (!file) return
  try {
    const response = await restoreAccountBackup(file)
    showSuccess(
      `${response.message}：恢复 ${response.data.accounts} 个账号，${response.data.custom_groups} 个分组，${response.data.custom_tags} 个标签`,
    )
    await refreshState(true)
  } catch (error: any) {
    showError(error?.response?.data?.detail || '恢复备份失败')
  }
}

async function handleImportFile(event: Event) {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  if (!file) return
  selectedImportFile.value = file
  selectedImportFileName.value = file.name
  importMode.value = 'file'
  input.value = ''
}

async function copyManualAuthorizeUrl() {
  if (!manualOauthForm.value.authorizeUrl) return
  try {
    await navigator.clipboard.writeText(manualOauthForm.value.authorizeUrl)
    showSuccess('已复制授权链接')
  } catch {
    showError('复制授权链接失败')
  }
}

async function startManualOauthFlow() {
  if (!oauthSettingsReady.value) {
    showError('请先在系统设置中配置 Client ID 和 Redirect URI')
    return
  }
  const email = manualOauthForm.value.email.trim()
  if (!email || !email.includes('@')) {
    showError('请输入正确的邮箱地址')
    return
  }
  manualOauthForm.value.running = true
  try {
    const response = await startManualOauth(email, manualOauthForm.value.password)
    manualOauthForm.value = {
      ...manualOauthForm.value,
      sessionId: response.data.session_id,
      authorizeUrl: response.data.authorize_url,
      clientId: response.data.client_id,
      redirectUri: response.data.redirect_uri,
      expiresIn: response.data.expires_in,
    }
    showSuccess('授权链接已生成，请按说明完成微软授权')
  } catch (error: any) {
    showError(error?.response?.data?.detail || '生成授权链接失败')
  } finally {
    manualOauthForm.value.running = false
  }
}

async function submitImport() {
  if (importMode.value === 'manual') {
    if (!manualOauthForm.value.sessionId || !manualOauthForm.value.authorizeUrl) {
      showError('请先生成授权链接')
      return
    }
    if (!manualOauthForm.value.callbackUrl.trim()) {
      showError('请粘贴完整回调地址')
      return
    }
    manualOauthForm.value.running = true
    try {
      const response = await completeManualOauth(
        manualOauthForm.value.sessionId,
        manualOauthForm.value.callbackUrl.trim(),
      )
      showSuccess(response.message)
      importDialogOpen.value = false
      await refreshState(true)
    } catch (error: any) {
      showError(error?.response?.data?.detail || '微软授权添加失败')
    } finally {
      manualOauthForm.value.running = false
    }
    return
  }
  try {
    let payloadFile: File | null = null
    if (importMode.value === 'text') {
      if (!importText.value.trim()) {
        showError('请输入账号文本')
        return
      }
      payloadFile = new File([importText.value], 'accounts.txt', { type: 'text/plain' })
    } else {
      payloadFile = selectedImportFile.value
      if (!payloadFile) {
        showError('请选择 TXT 文件')
        return
      }
    }
    const response = await importAccounts(payloadFile, importGroupName.value)
    showSuccess(response.message)
    importDialogOpen.value = false
    await refreshState(true)
  } catch (error: any) {
    showError(error?.response?.data?.detail || '导入失败')
  }
}

function openBatchEditDialog() {
  if (!hasSelection.value) {
    showError('请先勾选邮箱')
    return
  }
  batchGroupName.value = '未分组'
  batchTagNames.value = []
  batchEditDialogOpen.value = true
}

async function submitBatchGroup() {
  if (!checkedAccounts.value.length) {
    showError('请先勾选邮箱')
    return
  }
  try {
    const response = await batchAssignAccountGroup(checkedAccounts.value, batchGroupName.value)
    showSuccess(response.message)
    batchEditDialogOpen.value = false
    await refreshState(true)
  } catch (error: any) {
    showError(error?.response?.data?.detail || '批量修改分组失败')
  }
}

async function submitBatchTags(mode: 'add' | 'remove') {
  if (!checkedAccounts.value.length) {
    showError('请先勾选邮箱')
    return
  }
  if (!batchTagNames.value.length) {
    showError('请选择标签')
    return
  }
  try {
    const response = await batchSetAccountTags(checkedAccounts.value, batchTagNames.value, mode)
    showSuccess(response.message)
    await refreshState(true)
  } catch (error: any) {
    showError(error?.response?.data?.detail || '批量修改标签失败')
  }
}

async function handleCreateGroup() {
  taxonomyDialog.value = {
    open: true,
    type: 'group',
    mode: 'create',
    original_name: '',
    form: { name: '', color: '#D6EAF8', priority: 100, locked: false },
  }
}

async function handleCreateTag() {
  taxonomyDialog.value = {
    open: true,
    type: 'tag',
    mode: 'create',
    original_name: '',
    form: { name: '', color: '#BFDBFE', priority: 100, locked: false },
  }
}

async function handleExportAccounts() {
  try {
    const exportEmails =
      checkedAccounts.value.length > 0
        ? checkedAccounts.value
        : selectedGroupKey.value === '__starred__'
          ? visibleAccountsAll.value.map((account) => account.email)
          : undefined
    const response = await exportAccounts({
      groupName: selectedGroupKey.value,
      emails: exportEmails,
    })
    const blob = new Blob([response.data], { type: 'text/plain;charset=utf-8' })
    const url = URL.createObjectURL(blob)
    const anchor = document.createElement('a')
    anchor.href = url
    anchor.download = 'easymail-export.txt'
    anchor.click()
    URL.revokeObjectURL(url)
    showSuccess('邮箱导出完成')
  } catch (error: any) {
    showError(error?.response?.data?.detail || '邮箱导出失败')
  }
}

function selectGroup(groupKey: string) {
  selectedGroupKey.value = groupKey
  checkedMailKeys.value = []
  if (groupKey === '__all__') {
    selectedAccountEmail.value = null
  }
}

function selectTag(tagKey: string) {
  selectedTagKey.value = tagKey
  checkedMailKeys.value = []
}

function toggleAccount(email: string, checked: boolean) {
  checkedAccounts.value = checked
    ? Array.from(new Set([...checkedAccounts.value, email]))
    : checkedAccounts.value.filter((item) => item !== email)
}

function toggleAllAccounts(checked: boolean) {
  checkedAccounts.value = checked ? visibleAccountsAll.value.map((item) => item.email) : []
}

async function filterAccount(email: string) {
  selectedAccountEmail.value = email
  checkedMailKeys.value = []
}

async function filterAllMails() {
  selectedAccountEmail.value = null
  checkedMailKeys.value = []
}

function computeContextMenuY(eventY: number, estimatedHeight: number) {
  const margin = 16
  const maxTop = window.innerHeight - estimatedHeight - margin
  if (eventY <= maxTop) {
    return Math.max(margin, eventY)
  }
  return Math.max(margin, eventY - estimatedHeight + 36)
}

function openGroupContextMenu(event: MouseEvent, group: GroupOption) {
  if (group.key === '__all__' || group.key === '__starred__' || group.key === '未分组') return
  contextMenu.value = {
    visible: true,
    x: Math.min(event.clientX, window.innerWidth - 280),
    y: computeContextMenuY(event.clientY, 180),
    kind: 'group',
    email: '',
    name: group.key,
    submenu_side: 'right',
  }
}

function openTagContextMenu(event: MouseEvent, tag: TagOption) {
  contextMenu.value = {
    visible: true,
    x: Math.min(event.clientX, window.innerWidth - 280),
    y: computeContextMenuY(event.clientY, 180),
    kind: 'tag',
    email: '',
    name: tag.key,
    submenu_side: 'right',
  }
}

function isImapModeAccount(account: MailAccountSummary) {
  const method = String(account.auth_method || '').trim()
  return Boolean(method && method !== '-' && method !== 'Graph API')
}

function statusTextClass(status: string) {
  if (status === '登录成功') return 'text-sky-600 dark:text-sky-400'
  if (status === '登录失败' || status === '收信失败') return 'text-red-500 dark:text-red-400'
  if (status === '收信中' || status === '登录中') return 'text-blue-500 dark:text-blue-400'
  return 'text-gray-900 dark:text-white'
}

function toggleMailChecked(localKey: string, checked: boolean) {
  checkedMailKeys.value = checked
    ? Array.from(new Set([...checkedMailKeys.value, localKey]))
    : checkedMailKeys.value.filter((key) => key !== localKey)
}

function toggleSelectAllPageMails() {
  const pageKeys = paginatedMails.value.map((item) => item.local_key)
  if (!pageKeys.length) return
  if (allPageMailsChecked.value) {
    const pageSet = new Set(pageKeys)
    checkedMailKeys.value = checkedMailKeys.value.filter((key) => !pageSet.has(key))
  } else {
    checkedMailKeys.value = Array.from(new Set([...checkedMailKeys.value, ...pageKeys]))
  }
}

function formatAttachmentSize(size: number) {
  const bytes = Number(size) || 0
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1).replace(/\.0$/, '')} KB`
  return `${(bytes / (1024 * 1024)).toFixed(1).replace(/\.0$/, '')} MB`
}

function parseDownloadFilename(contentDisposition: string | undefined, fallback: string) {
  const header = String(contentDisposition || '')
  const utf8Match = header.match(/filename\*=UTF-8''([^;]+)/i)
  if (utf8Match) {
    try {
      return decodeURIComponent(utf8Match[1].trim().replace(/^"|"$/g, '')) || fallback
    } catch {
      return fallback
    }
  }
  const plainMatch = header.match(/filename="?([^";]+)"?/i)
  return plainMatch?.[1] || fallback
}

function triggerBlobDownload(blob: Blob, filename: string) {
  const url = URL.createObjectURL(blob)
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = filename || 'attachment'
  anchor.style.display = 'none'
  document.body.appendChild(anchor)
  anchor.click()
  anchor.remove()
  window.setTimeout(() => URL.revokeObjectURL(url), 1000)
}

async function handleDownloadAttachment(mail: MailItem, att: MailAttachment) {
  if (downloadingAttachmentId.value) return
  downloadingAttachmentId.value = att.id
  try {
    const response = await downloadMailAttachment(mail.local_key, att.id)
    const filename = parseDownloadFilename(response.headers?.['content-disposition'], att.name || 'attachment')
    triggerBlobDownload(new Blob([response.data], { type: att.content_type || 'application/octet-stream' }), filename)
    showSuccess(`开始下载：${filename}`)
  } catch (error: any) {
    showError(error?.response?.data?.detail || '附件下载失败')
  } finally {
    downloadingAttachmentId.value = ''
  }
}

async function handleDownloadAllAttachments(mail: MailItem) {
  if (downloadingAllAttachments.value) return
  downloadingAllAttachments.value = true
  try {
    const response = await downloadAllMailAttachments(mail.local_key)
    const filename = parseDownloadFilename(response.headers?.['content-disposition'], 'attachments.zip')
    triggerBlobDownload(new Blob([response.data], { type: 'application/zip' }), filename)
    showSuccess(`附件打包下载已开始：${filename}`)
  } catch (error: any) {
    showError(error?.response?.data?.detail || '全部附件打包下载失败')
  } finally {
    downloadingAllAttachments.value = false
  }
}

async function handleMarkCheckedMailsRead(isRead = true) {
  if (!checkedMailKeys.value.length || markingMailsRead.value) return
  markingMailsRead.value = true
  try {
    const response = await markMailsRead(checkedMailKeys.value, isRead)
    showSuccess(response.message)
    checkedMailKeys.value = []
    await refreshState(true)
  } catch (error: any) {
    showError(error?.response?.data?.detail || '批量标记已读失败')
  } finally {
    markingMailsRead.value = false
  }
}

function confirmDeleteMails(localKeys: string[]) {
  const uniqueKeys = Array.from(new Set(localKeys.filter(Boolean)))
  if (!uniqueKeys.length) return
  const countText = uniqueKeys.length === 1 ? '这封邮件' : `选中的 ${uniqueKeys.length} 封邮件`
  openConfirmDialog(
    '删除邮件',
    `确定永久删除${countText}吗？将同步从远程邮箱与本地缓存中移除，操作不可恢复。`,
    async () => {
      deletingMails.value = true
      try {
        const response = await deleteMails(uniqueKeys)
        const deletedSet = new Set(response.data.deleted_keys || [])
        checkedMailKeys.value = checkedMailKeys.value.filter((key) => !deletedSet.has(key))
        if (selectedMailKey.value && deletedSet.has(selectedMailKey.value)) {
          stopBodyPolling()
          selectedMailKey.value = ''
          selectedMailDetail.value = null
          selectedBodyTask.value = null
          openingMail.value = false
        }
        showSuccess(response.message)
        await refreshState(true)
      } catch (error: any) {
        showError(error?.response?.data?.detail || '删除邮件失败')
      } finally {
        deletingMails.value = false
      }
    },
  )
}

function accountCanSendGraph(email: string) {
  return Boolean(allAccounts.value.find((item) => item.email === email)?.can_send_graph)
}

function openComposeModal(accountEmail: string) {
  if (!accountEmail) return
  const sameAccount = composeDialog.value.accountEmail === accountEmail
  composeDialog.value = {
    open: true,
    accountEmail,
    recipients: sameAccount ? composeDialog.value.recipients : '',
    cc: sameAccount ? composeDialog.value.cc : '',
    subject: sameAccount ? composeDialog.value.subject : '',
    body: sameAccount ? composeDialog.value.body : '',
    sending: false,
    error: '',
    errorType: 'error',
    reauthRequired: false,
  }
}

function openComposeFromMenu() {
  const email = contextMenu.value.email
  closeContextMenu()
  openComposeModal(email)
}

function closeComposeModal() {
  if (composeDialog.value.sending) return
  composeDialog.value.open = false
}

async function reauthorizeComposeAccount() {
  const email = composeDialog.value.accountEmail
  if (!email) return
  composeDialog.value.open = false
  await startGraphReauthForEmail(email)
}

function parseEmailListInput(raw: string): string[] {
  return String(raw || '')
    .split(/[,;\n，；]+/)
    .map((item) => item.trim())
    .filter(Boolean)
}

async function handleSubmitComposeMail() {
  if (composeDialog.value.sending) return
  const recipients = parseEmailListInput(composeDialog.value.recipients)
  const cc = parseEmailListInput(composeDialog.value.cc)
  const emailRegex = /^[^\s@]+@[^\s@]+\.[^\s@]+$/
  if (!recipients.length) {
    composeDialog.value.error = '请至少填写一个收件人邮箱地址'
    composeDialog.value.errorType = 'error'
    composeDialog.value.reauthRequired = false
    return
  }
  const invalidTo = recipients.find((addr) => !emailRegex.test(addr))
  if (invalidTo) {
    composeDialog.value.error = `收件人邮箱格式无效：${invalidTo}`
    composeDialog.value.errorType = 'error'
    composeDialog.value.reauthRequired = false
    return
  }
  const invalidCc = cc.find((addr) => !emailRegex.test(addr))
  if (invalidCc) {
    composeDialog.value.error = `抄送邮箱格式无效：${invalidCc}`
    composeDialog.value.errorType = 'error'
    composeDialog.value.reauthRequired = false
    return
  }
  if (!composeDialog.value.subject.trim() && !composeDialog.value.body.trim()) {
    composeDialog.value.error = '主题和正文不能同时为空'
    composeDialog.value.errorType = 'error'
    composeDialog.value.reauthRequired = false
    return
  }

  composeDialog.value.sending = true
  composeDialog.value.error = ''
  composeDialog.value.reauthRequired = false
  try {
    const response = await sendGraphMail({
      account_email: composeDialog.value.accountEmail,
      recipients,
      cc,
      subject: composeDialog.value.subject,
      body: composeDialog.value.body,
    })
    showSuccess(response.message || '邮件已提交发送')
    composeDialog.value.recipients = ''
    composeDialog.value.cc = ''
    composeDialog.value.subject = ''
    composeDialog.value.body = ''
    composeDialog.value.open = false
  } catch (error: any) {
    const detail = error?.response?.data?.detail
    if (detail && typeof detail === 'object') {
      composeDialog.value.error = detail.message || '邮件发送失败'
      composeDialog.value.reauthRequired = Boolean(detail.reauth_required)
      composeDialog.value.errorType =
        detail.code === 'GRAPH_SEND_RESULT_UNKNOWN' || detail.code === 'GRAPH_SEND_THROTTLED' ? 'warning' : 'error'
    } else {
      composeDialog.value.error =
        typeof detail === 'string' && detail
          ? detail
          : '网络超时或连接中断，发送结果不确定，请先确认后再决定是否重发'
      composeDialog.value.errorType = typeof detail === 'string' && detail ? 'error' : 'warning'
      composeDialog.value.reauthRequired = false
    }
  } finally {
    composeDialog.value.sending = false
  }
}

async function handleOpenMail(mail: MailItem) {
  const seq = ++mailOpenSeq
  stopBodyPolling()
  selectedMailKey.value = mail.local_key
  openingMail.value = true
  translatedMailBody.value = ''
  showingTranslatedBody.value = false
  translatedMailHtml.value = ''
  showingTranslatedHtml.value = false
  translatingBody.value = false
  showingRawBody.value = false
  allowRemoteImages.value = false
  selectedBodyTask.value = null

  // Immediately switch detail header to target mail so previous mail never freezes on screen
  selectedMailDetail.value = {
    ...mail,
    body_text: '',
    body_html: '',
    attachments: [],
  }

  // Optimistically mark mail as read in local store so clicking feels instant
  if (dashboard.value?.settings.mark_read_on_open && mail.is_unread) {
    const listMail = dashboard.value.mails.find((item) => item.local_key === mail.local_key)
    if (listMail && listMail.is_unread) {
      listMail.is_unread = false
      const ownerAccount = dashboard.value.accounts.find((acc) => acc.email === mail.account_email)
      if (ownerAccount) {
        ownerAccount.unseen_count = Math.max(0, ownerAccount.unseen_count - 1)
      }
      dashboard.value.overview.unread_mails = Math.max(0, dashboard.value.overview.unread_mails - 1)
    }
  }

  try {
    const response = await openMail(mail.local_key)
    if (seq !== mailOpenSeq) return
    selectedMailDetail.value = response.data.mail
    selectedBodyTask.value = response.data.body_task
    openingMail.value = false
    if (
      selectedBodyTask.value.state === 'queued' ||
      selectedBodyTask.value.state === 'downloading'
    ) {
      startBodyPolling(mail.local_key, seq)
    } else {
      stopBodyPolling()
    }
  } catch (error: any) {
    if (seq !== mailOpenSeq) return
    openingMail.value = false
    showError(error?.response?.data?.detail || '打开邮件失败')
  }
}

async function handleToggleStar(mail: MailItem) {
  try {
    const response = await toggleMailStar(mail.local_key, !mail.is_starred)
    showSuccess(response.message)
    if (selectedMailDetail.value?.local_key === mail.local_key) {
      selectedMailDetail.value.is_starred = response.data.is_starred
    }
    await refreshState(true)
  } catch (error: any) {
    showError(error?.response?.data?.detail || '星标更新失败')
  }
}

function startBodyPolling(localKey: string, seq: number) {
  stopBodyPolling()
  bodyTimer = window.setInterval(async () => {
    if (seq !== mailOpenSeq || selectedMailKey.value !== localKey) {
      stopBodyPolling()
      return
    }
    try {
      const response = await getBodyStatus(localKey)
      if (seq !== mailOpenSeq || selectedMailKey.value !== localKey) {
        stopBodyPolling()
        return
      }
      selectedMailDetail.value = response.data.mail
      selectedBodyTask.value = response.data.body_task
      if (['done', 'error', 'idle'].includes(response.data.body_task.state)) {
        stopBodyPolling()
        await refreshState(true)
      }
    } catch {
      stopBodyPolling()
    }
  }, 800)
}

function stopBodyPolling() {
  if (bodyTimer) {
    window.clearInterval(bodyTimer)
    bodyTimer = null
  }
}

async function refreshMailBody() {
  if (!selectedMailDetail.value) return
  translatedMailBody.value = ''
  showingTranslatedBody.value = false
  translatedMailHtml.value = ''
  showingTranslatedHtml.value = false
  showingRawBody.value = false
  allowRemoteImages.value = false
  await handleOpenMail(selectedMailDetail.value)
}

async function handleRawBody() {
  if (!selectedMailDetail.value) return
  if (showingRawBody.value) {
    showingRawBody.value = false
    allowRemoteImages.value = false
    return
  }
  if (selectedMailDetail.value.body_html) {
    showingRawBody.value = true
    showingTranslatedBody.value = false
    return
  }
  loadingRawBody.value = true
  try {
    const response = await loadRawMailBody(selectedMailDetail.value.local_key)
    selectedMailDetail.value = response.data.mail
    showingRawBody.value = true
    showingTranslatedBody.value = false
    allowRemoteImages.value = false
  } catch (error: any) {
    showError(error?.response?.data?.detail || '原始正文加载失败')
  } finally {
    loadingRawBody.value = false
  }
}

async function handleTranslateBody() {
  if (!selectedMailDetail.value) return
  const targetKey = selectedMailDetail.value.local_key

  // HTML layout-preserving translation when viewing raw HTML
  if (showingRawBody.value && selectedMailDetail.value.body_html) {
    if (translatedMailHtml.value) {
      showingTranslatedHtml.value = !showingTranslatedHtml.value
      return
    }
    translatingBody.value = true
    try {
      const response = await translateHtml(selectedMailDetail.value.body_html)
      if (selectedMailKey.value !== targetKey) return
      translatedMailHtml.value = response.data.translated_html
      showingTranslatedHtml.value = true
    } catch (error: any) {
      if (selectedMailKey.value === targetKey) {
        showError(error?.response?.data?.detail || 'HTML 正文翻译失败')
      }
    } finally {
      if (selectedMailKey.value === targetKey) {
        translatingBody.value = false
      }
    }
    return
  }

  if (!selectedMailDetail.value.body_text) return
  if (translatedMailBody.value) {
    showingTranslatedBody.value = !showingTranslatedBody.value
    return
  }
  const sourceText = selectedMailDetail.value.body_text
  translatingBody.value = true
  try {
    const response = await translateText(sourceText)
    if (selectedMailKey.value !== targetKey) {
      return
    }
    translatedMailBody.value = response.data.translated_text
    showingRawBody.value = false
    showingTranslatedBody.value = true
  } catch (error: any) {
    if (selectedMailKey.value === targetKey) {
      showError(error?.response?.data?.detail || '正文翻译失败')
    }
  } finally {
    if (selectedMailKey.value === targetKey) {
      translatingBody.value = false
    }
  }
}

async function handleReceiveAll() {
  try {
    const response = await receiveAccounts({ emails: [], include_all: true })
    showSuccess(response.message)
    await refreshState(true)
  } catch (error: any) {
    showError(error?.response?.data?.detail || '收件失败')
  }
}

async function handleReceiveChecked() {
  try {
    const response = await receiveAccounts({ emails: checkedAccounts.value, priority: true })
    showSuccess(response.message)
    await refreshState(true)
    window.setTimeout(() => refreshState(true), 1200)
  } catch (error: any) {
    showError(error?.response?.data?.detail || '收件失败')
  }
}

async function handleReloginChecked() {
  try {
    const response = await reloginAccounts({ emails: checkedAccounts.value, priority: true })
    showSuccess(response.message)
    await refreshState(true)
  } catch (error: any) {
    showError(error?.response?.data?.detail || '重新登录失败')
  }
}

async function handleDeleteChecked() {
  if (!checkedAccounts.value.length) return
  openConfirmDialog(
    '删除邮箱',
    `确定删除 ${checkedAccounts.value.length} 个邮箱及其本地缓存吗？`,
    async () => {
      try {
        const response = await deleteAccounts(checkedAccounts.value)
        checkedAccounts.value = []
        selectedMailKey.value = ''
        selectedMailDetail.value = null
        selectedBodyTask.value = null
        showSuccess(response.message)
        await refreshState(true)
      } catch (error: any) {
        showError(error?.response?.data?.detail || '删除失败')
      }
    },
  )
}

function openContextMenu(event: MouseEvent, email: string) {
  contextMenu.value = {
    visible: true,
    x: Math.min(event.clientX, window.innerWidth - 280),
    y: computeContextMenuY(event.clientY, 430),
    kind: 'account',
    email,
    name: '',
    submenu_side: event.clientX > window.innerWidth - 430 ? 'left' : 'right',
  }
  contextSubmenuOpen.value = false
}

function closeContextMenu() {
  contextMenu.value.visible = false
  contextSubmenuOpen.value = false
}

async function openEditAccountFromMenu() {
  const email = contextMenu.value.email
  closeContextMenu()
  try {
    const [response, proxiesRes] = await Promise.all([
      getAccountDetail(email),
      getProxies().catch(() => ({ data: { items: [] } })),
    ])
    availableProxies.value = proxiesRes.data.items || []
    editAccountForm.value = {
      original_email: email,
      ...response.data.account,
      proxy_id: response.data.account.proxy_id ?? null,
    }
    editAccountOpen.value = true
  } catch (error: any) {
    showError(error?.response?.data?.detail || '读取账号详情失败')
  }
}

async function handleSaveAccountEdit() {
  try {
    const response = await updateAccount(editAccountForm.value)
    showSuccess(response.message)
    editAccountOpen.value = false
    await refreshState(true)
  } catch (error: any) {
    showError(error?.response?.data?.detail || '账号保存失败')
  }
}

function openGroupEditor(mode: 'edit') {
  const target = customGroups.value.find((item) => item.name === contextMenu.value.name)
  if (!target) return
  taxonomyDialog.value = {
    open: true,
    type: 'group',
    mode,
    original_name: target.name,
    form: { name: target.name, color: target.color, priority: target.priority, locked: target.locked },
  }
  closeContextMenu()
}

function openTagEditor(mode: 'edit') {
  const target = customTags.value.find((item) => item.name === contextMenu.value.name)
  if (!target) return
  taxonomyDialog.value = {
    open: true,
    type: 'tag',
    mode,
    original_name: target.name,
    form: { name: target.name, color: target.color, priority: target.priority, locked: false },
  }
  closeContextMenu()
}

async function saveTaxonomyDialog() {
  try {
    if (taxonomyDialog.value.type === 'group') {
      const response =
        taxonomyDialog.value.mode === 'create'
          ? await createGroupDetailed(taxonomyDialog.value.form)
          : await updateGroup({
              original_name: taxonomyDialog.value.original_name,
              ...taxonomyDialog.value.form,
            })
      if (dashboard.value) {
        dashboard.value.settings.custom_groups = response.data.custom_groups
      }
      showSuccess(response.message)
    } else {
      const response =
        taxonomyDialog.value.mode === 'create'
          ? await createTag(taxonomyDialog.value.form)
          : await updateTag({
              original_name: taxonomyDialog.value.original_name,
              ...taxonomyDialog.value.form,
            })
      if (dashboard.value) {
        dashboard.value.settings.custom_tags = response.data.custom_tags
      }
      showSuccess(response.message)
    }
    taxonomyDialog.value.open = false
    await refreshState(true)
  } catch (error: any) {
    showError(error?.response?.data?.detail || '保存失败')
  }
}

async function handleDeleteGroup() {
  const name = contextMenu.value.name
  closeContextMenu()
  openConfirmDialog(
    '删除分组',
    `确定删除分组 ${name} 吗？该分组下邮箱会自动归到未分组。`,
    async () => {
      try {
        const response = await deleteGroup(name)
        if (dashboard.value) {
          dashboard.value.settings.custom_groups = response.data.custom_groups
        }
        if (selectedGroupKey.value === name) {
          selectedGroupKey.value = '未分组'
        }
        showSuccess(response.message)
        await refreshState(true)
      } catch (error: any) {
        showError(error?.response?.data?.detail || '删除分组失败')
      }
    },
  )
}

async function handleDeleteTag() {
  const name = contextMenu.value.name
  closeContextMenu()
  openConfirmDialog(
    '删除标签',
    `确定删除标签 ${name} 吗？该标签会从所有邮箱中移除。`,
    async () => {
      try {
        const response = await deleteTag(name)
        if (dashboard.value) {
          dashboard.value.settings.custom_tags = response.data.custom_tags
        }
        if (selectedTagKey.value === name) {
          selectedTagKey.value = ''
        }
        showSuccess(response.message)
        await refreshState(true)
      } catch (error: any) {
        showError(error?.response?.data?.detail || '删除标签失败')
      }
    },
  )
}

async function copyEmail(email: string) {
  closeContextMenu()
  await copyText(email, `已复制: ${email}`)
}

async function copyVerificationCode(code: string) {
  await copyText(code, `验证码已复制: ${code}`)
}

async function copyText(value: string, successMessage: string) {
  try {
    if (navigator.clipboard?.writeText) {
      await navigator.clipboard.writeText(value)
    } else {
      const textarea = document.createElement('textarea')
      textarea.value = value
      textarea.setAttribute('readonly', 'true')
      textarea.style.position = 'fixed'
      textarea.style.opacity = '0'
      document.body.appendChild(textarea)
      textarea.select()
      document.execCommand('copy')
      document.body.removeChild(textarea)
    }
    showSuccess(successMessage)
  } catch {
    try {
      const textarea = document.createElement('textarea')
      textarea.value = value
      textarea.setAttribute('readonly', 'true')
      textarea.style.position = 'fixed'
      textarea.style.opacity = '0'
      document.body.appendChild(textarea)
      textarea.select()
      const copied = document.execCommand('copy')
      document.body.removeChild(textarea)
      if (copied) {
        showSuccess(successMessage)
        return
      }
    } catch {
      // Ignore and fall through to toast error.
    }
    showError('复制失败')
  }
}

async function copyAccountNote(note: string) {
  try {
    await navigator.clipboard.writeText(note)
    showSuccess('备注已复制')
  } catch {
    showError('复制备注失败')
  }
}

async function assignGroupFromMenu(groupName: string) {
  const email = contextMenu.value.email
  closeContextMenu()
  try {
    const response = await assignAccountGroup(email, groupName)
    showSuccess(response.message)
    await refreshState(true)
  } catch (error: any) {
    showError(error?.response?.data?.detail || '分组更新失败')
  }
}

async function toggleTagFromMenu(tagName: string) {
  const email = contextMenu.value.email
  const account = allAccounts.value.find((item) => item.email === email)
  if (!account) return
  const tags = account.tags.includes(tagName)
    ? account.tags.filter((item) => item !== tagName)
    : [...account.tags, tagName]
  try {
    const response = await setAccountTags(email, tags)
    showSuccess(response.message)
    if (editAccountForm.value.original_email === email) {
      editAccountForm.value.tags = response.data.tags
    }
    await refreshState(true)
  } catch (error: any) {
    showError(error?.response?.data?.detail || '标签更新失败')
  }
}

async function runSingleReceive(email: string) {
  closeContextMenu()
  try {
    const response = await receiveAccounts({ emails: [email], priority: true })
    showSuccess(response.message)
    await refreshState(true)
    window.setTimeout(() => refreshState(true), 1200)
  } catch (error: any) {
    showError(error?.response?.data?.detail || '收件失败')
  }
}

async function runSingleRelogin(email: string) {
  closeContextMenu()
  try {
    const response = await reloginAccounts({ emails: [email], priority: true })
    showSuccess(response.message)
    await refreshState(true)
  } catch (error: any) {
    showError(error?.response?.data?.detail || '重新登录失败')
  }
}

async function applyFlag(color: string) {
  const email = contextMenu.value.email
  try {
    const response = await updateFlag(email, color)
    showSuccess(response.message)
    await refreshState(true)
  } catch (error: any) {
    showError(error?.response?.data?.detail || '旗标更新失败')
  }
}
</script>
