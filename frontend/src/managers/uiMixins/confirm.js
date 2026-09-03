/**
 * UIManager - 工具执行确认弹窗模块（mixins）
 *
 * 多对话并行确认模型（v2）：
 *   - 确认请求按 chat_id 归属，登记在 _confirmQueue(Map<chatId, {req, resolve}>)。
 *   - 页面为单容器设计，同一时刻只展示“当前激活对话”，因此弹窗只在
 *     请求所属对话被查看时渲染：激活对话有待确认 → 立即弹出；
 *     后台对话的确认只登记不渲染，其生成流程在该处挂起等待（无超时），
 *     用户切回该对话时由 refreshConfirmForChat() 渲染。
 *   - closeToolConfirm(chatId, force) 只清理指定对话的登记/弹窗，绝不误伤其它对话。
 *   - 决策回传统一由 chatManager 完成（/api/chat/confirm -> req_id）。
 */
export const confirmMixin = {
    /**
     * 请求用户确认执行工具（按对话登记）。
     * @param {string} chatId 请求所属对话
     * @param {{req_id, chat_id, tool, permission, args_preview, allow_long}} req
     * @returns {Promise<{action:'allow'|'allow_long'|'reject', remember?:string, reason?:string}|null>}
     */
    askToolConfirm(chatId, req) {
        // 同 chat 理论不会并发两个确认（后端禁止同对话并行生成），防御性覆盖
        const prev = this._confirmQueue.get(chatId);
        if (prev) {
            this._confirmQueue.delete(chatId);
            prev.resolve({ action: 'reject', reason: '新的确认请求覆盖了上一个' });
        }
        const promise = new Promise((resolve) => {
            this._confirmQueue.set(chatId, { req, resolve });
            // 侧边栏对应对话卡片点亮“待确认”白点
            this._refreshConfirmDots();
            // 若该对话正被查看，立即弹出；否则仅登记，等切回该对话时再显示
            const active = window.app?.chatManager?.currentChatId;
            if (active === chatId) this._showConfirmOverlay(chatId, req);
        });
        return promise;
    },

    /**
     * 关闭指定对话的确认（可带 forceReject=true 用于停止/异常）。
     * 只处理 chatId 对应项；其它对话的登记/弹窗不受影响。
     */
    closeToolConfirm(chatId, forceReject = false) {
        const item = chatId ? this._confirmQueue.get(chatId) : null;
        if (item) {
            this._confirmQueue.delete(chatId);
            if (forceReject) {
                item.resolve({ action: 'reject', reason: '用户停止了生成' });
            } else {
                item.resolve(null);
            }
        }
        if (this._confirmActiveChatId === chatId) this._hideConfirmOverlay();
        this._refreshConfirmDots();
        // 防御：无 chatId 调用时兜底清理全部（旧调用方遗漏时不致残留）
        if (!chatId && this._confirmQueue.size > 0) {
            for (const [cid, it] of this._confirmQueue) {
                it.resolve(forceReject ? { action: 'reject', reason: '用户停止了生成' } : null);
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
     * 全量同步侧边栏对话卡片的“待确认”白点：
     * _confirmQueue 中有登记的对话卡片点亮，已决策/取消的熄灭。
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
    },

    _showConfirmOverlay(chatId, req) {
        // 先收起可能残留的旧 overlay（仅隐藏，不 resolve，队列保留）
        this._hideConfirmOverlay();

        const overlay = document.createElement('div');
        overlay.className = 'tool-modal-overlay';
        overlay.style.cssText = 'position:fixed;inset:0;z-index:2147483647;background:rgba(0,0,0,0.4);display:flex;align-items:center;justify-content:center;padding:20px;';

        const badge = req.permission === 'dangerous' ? '危险操作' : '需要确认';
        const showLong = !!req.allow_long;
        const chatTag = (req.chat_id || chatId || '').toString();
        const chatHint = chatTag ? `<span style="font-size:12px;color:#666;margin-left:8px;">对话 ${this.escapeHtml(chatTag.slice(-6))}</span>` : '';

        const html = `
            <div style="max-width:640px;width:100%;background:#fff;border-radius:14px;box-shadow:0 16px 48px rgba(0,0,0,0.22);overflow:hidden;font-family:system-ui,-apple-system,'Segoe UI',Roboto,sans-serif;color:#222;">
                <div style="padding:18px 20px 14px;border-bottom:1px solid #ececec;display:flex;align-items:center;gap:10px;">
                    <span style="font-size:16px;">🔧</span>
                    <span style="font-size:15px;font-weight:600;flex:1;">请求执行工具：${this.escapeHtml(req.tool || '')}</span>
                    ${chatHint}
                    <span style="font-size:12px;color:#888;background:#f2f2f2;border-radius:20px;padding:3px 10px;white-space:nowrap;">${badge}</span>
                </div>
                <div style="padding:16px 20px;">
                    <div style="font-size:12px;color:#666;margin-bottom:6px;">执行内容</div>
                    <pre style="white-space:pre-wrap;word-break:break-all;background:#f6f6f6;border:1px solid #ececec;border-radius:8px;padding:12px;max-height:200px;overflow:auto;font-size:12px;line-height:1.6;color:#333;margin:0;">${this.escapeHtml(req.args_preview || '')}</pre>
                </div>
                <div style="padding:0 20px 16px;">
                    <label style="display:flex;align-items:center;gap:8px;font-size:13px;color:#444;cursor:pointer;">
                        <input type="checkbox" id="confirm-remember" checked /> 本对话内记住该选择，之后不再询问
                    </label>
                    ${showLong ? `
                    <label style="display:flex;align-items:center;gap:8px;font-size:13px;color:#444;cursor:pointer;margin-top:10px;">
                        <input type="checkbox" id="confirm-longrun" /> 该命令可能运行较久，允许长时间运行（不受默认超时限制）
                    </label>
                    <div style="font-size:12px;color:#999;margin-top:6px;line-height:1.6;">提示：下载 / 安装 / 编解码等长任务请勾选此项，避免中途被超时终止。</div>` : ''}
                </div>
                <div style="padding:14px 20px;border-top:1px solid #ececec;display:flex;justify-content:flex-end;gap:10px;background:#fafafa;">
                    <button data-act="reject" class="confirm-btn" style="border:1px solid #d9d9d9;background:#fff;color:#444;padding:8px 18px;border-radius:8px;font-size:14px;cursor:pointer;">拒绝</button>
                    <button data-act="allow" class="confirm-btn" style="border:none;background:#333;color:#fff;padding:8px 18px;border-radius:8px;font-size:14px;cursor:pointer;">允许</button>
                </div>
            </div>`;
        overlay.innerHTML = html;

        this._confirmActiveChatId = chatId;
        this._confirmOverlay = overlay;
        // 插入到 body 最末尾，确保不会被其他元素遮挡
        document.body.appendChild(overlay);

        // 结束：仅当该 overlay 仍是对应 chat 的最新弹窗时才生效（防切走/被关闭后的竞态）
        const finish = (decision) => {
            if (this._confirmActiveChatId !== chatId) return;
            const item = this._confirmQueue.get(chatId);
            this._confirmQueue.delete(chatId);
            this._hideConfirmOverlay();
            this._refreshConfirmDots();
            if (item) item.resolve(decision);
        };

        overlay.querySelectorAll('.confirm-btn').forEach(btn => {
            btn.style.transition = 'filter .15s ease';
            btn.addEventListener('mouseenter', () => { btn.style.filter = 'brightness(0.96)'; });
            btn.addEventListener('mouseleave', () => { btn.style.filter = ''; });
            btn.addEventListener('click', () => {
                const remember = overlay.querySelector('#confirm-remember')?.checked ? 'tool' : '';
                if (btn.dataset.act === 'reject') {
                    finish({ action: 'reject' });
                    return;
                }
                const longRun = !!overlay.querySelector('#confirm-longrun')?.checked;
                finish({ action: longRun ? 'allow_long' : 'allow', remember });
            });
        });

        overlay.addEventListener('click', (e) => {
            if (e.target === overlay) finish({ action: 'reject', reason: '用户关闭了弹窗' });
        });
    }
};
