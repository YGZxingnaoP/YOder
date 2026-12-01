/**
 * UIManager - 工具执行确认弹窗模块（mixins）
 *
 * 多对话并行确认模型：
 *   - 确认请求按 chat_id 归属，登记在 _confirmQueue(Map<chatId, {req, resolve}>)。
 *   - 同一时刻只展示“当前激活对话”的弹窗；后台对话只登记并点亮侧边栏白点，
 *     切回该对话时由 refreshConfirmForChat() 渲染（生成流程在该处等待）。
 *   - 危险命令的确认框会展示：风险类别、逐项影响、命令高亮、影响路径；
 *     默认不勾选“记住”，shell 工具只能记住“完全相同的这一条命令”。
 */
export const confirmMixin = {
    /**
     * 请求用户确认执行工具（按对话登记）。
     * @param {string} chatId 请求所属对话
     * @param {{req_id, chat_id, tool, permission, args_preview, risk, allow_long}} req
     * @returns {Promise<{action:'allow'|'allow_long'|'reject', remember?:string, reason?:string}|null>}
     */
    askToolConfirm(chatId, req) {
        const prev = this._confirmQueue.get(chatId);
        if (prev) {
            this._confirmQueue.delete(chatId);
            prev.resolve({ action: 'reject', reason: '新的确认请求覆盖了上一个' });
        }
        const promise = new Promise((resolve) => {
            this._confirmQueue.set(chatId, { req, resolve });
            this._refreshConfirmDots();
            const active = window.app?.chatManager?.currentChatId;
            if (active === chatId) this._showConfirmOverlay(chatId, req);
        });
        return promise;
    },

    /**
     * 关闭指定对话的确认（forceReject=true 用于停止/异常）。
     * 只处理 chatId 对应项；其它对话的登记/弹窗不受影响。
     */
    closeToolConfirm(chatId, forceReject = false) {
        const item = chatId ? this._confirmQueue.get(chatId) : null;
        if (item) {
            this._confirmQueue.delete(chatId);
            // 任何“关闭”都按拒绝处理：确认框消失绝不能被解释为放行
            item.resolve(forceReject
                ? { action: 'reject', reason: '用户停止了生成' }
                : { action: 'reject', reason: '确认框已关闭' });
        }
        if (this._confirmActiveChatId === chatId) this._hideConfirmOverlay();
        this._refreshConfirmDots();

        if (!chatId && this._confirmQueue.size > 0) {
            for (const [, it] of this._confirmQueue) {
                it.resolve({ action: 'reject', reason: forceReject ? '用户停止了生成' : '确认框已关闭' });
            }
            this._confirmQueue.clear();
            this._hideConfirmOverlay();
            this._refreshConfirmDots();
        }
    },

    /**
     * 切换激活对话后刷新弹窗：收起非目标对话的 overlay（不 resolve，保留登记），
     * 若目标对话有待确认则渲染。
     */
    refreshConfirmForChat(chatId) {
        if (this._confirmActiveChatId && this._confirmActiveChatId !== chatId) {
            this._hideConfirmOverlay();
        }
        const item = this._confirmQueue.get(chatId);
        if (item) this._showConfirmOverlay(chatId, item.req);
    },

    /**
     * 全量同步侧边栏对话卡片的“待确认”白点。
     */
    _refreshConfirmDots() {
        document.querySelectorAll('#chat-list .chat-item').forEach(el => {
            const chatId = el.dataset.chatId;
            const pending = this._confirmQueue.has(chatId);
            let dot = null;
            for (const child of el.children) {
                if (child.classList && child.classList.contains('confirm-dot')) { dot = child; break; }
            }
            if (pending && !dot) {
                dot = document.createElement('span');
                dot.className = 'confirm-dot';
                dot.title = '等待确认';
                dot.style.cssText = 'display:inline-block;width:7px;height:7px;border-radius:50%;background:#fff;' +
                    'box-shadow:0 0 0 2px rgba(0,0,0,0.35);margin:0 8px 0 2px;flex:0 0 auto;align-self:center;';
                const nameEl = el.querySelector('.chat-item-name');
                el.insertBefore(dot, nameEl || el.firstChild);
            } else if (!pending && dot) {
                dot.remove();
            }
        });
    },

    /** 当前是否正显示某对话的确认弹窗 */
    hasActiveConfirm(chatId) {
        return this._confirmActiveChatId === chatId;
    },

    _hideConfirmOverlay() {
        if (this._confirmOverlay) {
            this._confirmOverlay.remove();
            this._confirmOverlay = null;
        }
        this._confirmActiveChatId = null;
        if (this._confirmKeyHandler) {
            document.removeEventListener('keydown', this._confirmKeyHandler, true);
            this._confirmKeyHandler = null;
        }
    },

    _renderRiskTokens(risk) {
        const tokens = Array.isArray(risk?.tokens) ? risk.tokens : [];
        if (!tokens.length) {
            return `<pre class="risk-command-plain">${this.escapeHtml(risk?.preview || '')}</pre>`;
        }
        return `<pre class="risk-command">${tokens.map(t => {
            const kind = String(t.kind || 'arg').replace(/[^a-z-]/g, '');
            return `<span class="risk-token risk-token-${kind}">${this.escapeHtml(t.text || '')}</span>`;
        }).join('')}</pre>`;
    },

    _showConfirmOverlay(chatId, req) {
        this._hideConfirmOverlay();

        const risk = req.risk || {};
        const level = ['danger', 'warn', 'info'].includes(risk.level) ? risk.level : 'warn';
        const details = Array.isArray(risk.details) && risk.details.length
            ? risk.details : ['该操作需要你的确认'];
        const targets = Array.isArray(risk.targets) ? risk.targets.slice(0, 8) : [];
        const isShell = ['bash', 'powershell'].includes(req.tool);
        const levelText = { danger: '高风险', warn: '需注意', info: '一般' }[level];
        const summary = risk.summary || risk.category_label || (req.permission === 'dangerous' ? '危险操作' : '需要确认');
        const allowLabel = level === 'danger' ? '仍然允许' : '允许';
        const chatTag = String(req.chat_id || chatId || '');
        const previewForFallback = req.args_preview || '';

        const overlay = document.createElement('div');
        overlay.className = 'tool-modal-overlay tool-confirm-overlay';
        overlay.setAttribute('role', 'dialog');
        overlay.setAttribute('aria-modal', 'true');
        overlay.setAttribute('aria-label', '工具执行确认');

        const targetsHtml = targets.length
            ? `<div class="risk-targets"><span class="risk-targets-label">涉及路径</span>${targets.map(t =>
                `<code>${this.escapeHtml(t)}</code>`).join('')}</div>`
            : '';

        const html = `
            <div class="tool-confirm-box">
                <div class="tool-confirm-header">
                    <span class="tool-confirm-icon">🛡️</span>
                    <div class="tool-confirm-heading">
                        <div class="tool-confirm-title">请求执行工具：${this.escapeHtml(req.tool || '')}</div>
                        <div class="tool-confirm-sub">${this.escapeHtml(summary)}${chatTag ? ` · 对话 ${this.escapeHtml(chatTag.slice(-6))}` : ''}</div>
                    </div>
                    <span class="risk-badge risk-badge-${level}">${levelText}</span>
                </div>
                <div class="tool-confirm-body">
                    <div class="risk-section-label">将要执行的内容（危险关键字已高亮）</div>
                    ${this._renderRiskTokens({ ...risk, preview: previewForFallback })}
                    <ul class="risk-details">
                        ${details.map(d => `<li>${this.escapeHtml(d)}</li>`).join('')}
                    </ul>
                    ${targetsHtml}
                    <label class="confirm-option">
                        <input type="checkbox" id="confirm-remember" />
                        ${isShell
                            ? '本对话内记住这条完全相同的命令（不会放行其他命令）'
                            : '本对话内信任该工具（之后不再逐次询问）'}
                    </label>
                    ${req.allow_long ? `
                    <label class="confirm-option">
                        <input type="checkbox" id="confirm-longrun" />
                        该命令可能运行较久，允许长时间运行（不受默认超时限制）
                    </label>
                    <div class="confirm-hint">下载 / 安装 / 编解码等长任务可勾选此项，避免中途被超时终止。</div>` : ''}
                </div>
                <div class="tool-confirm-actions">
                    <span class="confirm-key-hint">Esc 取消 · Enter 触发当前按钮</span>
                    <button data-act="reject" class="confirm-btn confirm-btn-reject">拒绝</button>
                    <button data-act="allow" class="confirm-btn confirm-btn-allow confirm-btn-${level}">${allowLabel}</button>
                </div>
            </div>`;

        overlay.innerHTML = html;
        this._confirmActiveChatId = chatId;
        this._confirmOverlay = overlay;
        document.body.appendChild(overlay);

        const finish = (decision) => {
            if (this._confirmActiveChatId !== chatId) return;
            const item = this._confirmQueue.get(chatId);
            this._confirmQueue.delete(chatId);
            this._hideConfirmOverlay();
            this._refreshConfirmDots();
            if (item) item.resolve(decision);
        };

        overlay.querySelectorAll('.confirm-btn').forEach(btn => {
            btn.addEventListener('click', () => {
                const rememberChecked = !!overlay.querySelector('#confirm-remember')?.checked;
                if (btn.dataset.act === 'reject') {
                    finish({ action: 'reject' });
                    return;
                }
                const longRun = !!overlay.querySelector('#confirm-longrun')?.checked;
                finish({
                    action: longRun ? 'allow_long' : 'allow',
                    remember: rememberChecked ? (isShell ? 'command' : 'tool') : '',
                });
            });
        });

        overlay.addEventListener('click', (e) => {
            if (e.target === overlay) finish({ action: 'reject', reason: '用户关闭了弹窗' });
        });

        // Esc 拒绝；Enter 只触发当前聚焦的按钮（默认焦点在“拒绝”上，避免误放行）
        this._confirmKeyHandler = (e) => {
            if (e.key === 'Escape') {
                e.preventDefault();
                e.stopPropagation();
                finish({ action: 'reject', reason: '用户按 Esc 取消' });
            }
        };
        document.addEventListener('keydown', this._confirmKeyHandler, true);

        // 始终默认聚焦“拒绝”，避免用户习惯性回车导致危险操作被放行
        const focusTarget = overlay.querySelector('.confirm-btn-reject');
        focusTarget?.focus();
    }
};
