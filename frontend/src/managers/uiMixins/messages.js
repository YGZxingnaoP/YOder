/**
 * UIManager - 消息渲染模块（mixins）
 * 通过 Object.assign 挂载到 UIManager.prototype
 */

/**
 * 清空视图并重置 DOM 映射（切换对话时调用）
 */
export const messageMixin = {
    resetChatView() {
        const messagesDiv = document.getElementById('messages');
        if (messagesDiv) messagesDiv.innerHTML = '';
        this._renderedMessageEls.clear();
        const list = document.getElementById('tool-records-list');
        if (list) list.innerHTML = '';
        this._renderedToolEls.clear();
        const todoPanel = document.getElementById('todolist-panel');
        if (todoPanel) todoPanel.style.display = 'none';
        this._justReset = true;
    },

    /**
     * 增量同步消息列表：创建新 DOM、复用已有 DOM、删除多余 DOM
     */
    syncMessages(messages) {
        const container = document.getElementById('messages');
        if (!container) return;

        const seen = new Set();
        for (const msg of messages) {
            seen.add(msg.id);
            let el = this._renderedMessageEls.get(msg.id);
            if (!el) {
                el = this.buildMessageDom(msg);
                this._renderedMessageEls.set(msg.id, el);
                container.appendChild(el);
            }
            this.updateMessageDom(el, msg);
        }
        // 删除多余 DOM
        for (const [id, el] of this._renderedMessageEls) {
            if (!seen.has(id)) {
                el.remove();
                this._renderedMessageEls.delete(id);
            }
        }

        if (this._justReset) {
            const scrollContainer = document.getElementById('messages-container');
            if (scrollContainer) scrollContainer.scrollTop = scrollContainer.scrollHeight;
            this._justReset = false;
        } else {
            this.scrollToBottomIfNear();
        }
    },

    /**
     * 构建单个消息 DOM（不 append）
     */
    buildMessageDom(msg) {
        const el = document.createElement('div');
        if (msg.role === 'user') {
            el.className = 'message user';
            this._renderUserMessageDom(el, msg);
        } else {
            el.className = 'message assistant';
            el._built = false;
            this.updateAssistantMessageDom(el, msg);
        }
        return el;
    },

    /**
     * 增量更新消息 DOM（user 消息不变，assistant 消息更新 thinking/content）
     */
    updateMessageDom(el, msg) {
        if (msg.role === 'user') return;
        this.updateAssistantMessageDom(el, msg);
    },

    /**
     * 渲染 user 消息（文本 + 文件卡片 + 删除按钮）
     * 文件内容不再内联进 DOM 属性（避免超大文件卡死 / XSS），点击卡片时读取
     */
    _renderUserMessageDom(el, msg) {
        let html = '';
        if (msg.text) {
            html += `<div class="message-content">${this.renderMarkdown(msg.text)}</div>`;
        }
        if (msg.files && msg.files.length > 0) {
            html += '<div class="file-cards">';
            for (const f of msg.files) {
                const sizeStr = f.size > 1024 ? `${(f.size/1024).toFixed(1)}KB` : `${f.size}B`;
                const safeName = this.escapeHtml(f.name || '?');
                const attrName = this.escapeAttr(f.name || '?');
                const icon = f.kind === 'image' ? '🖼️' : '📎';
                html += `<div class="file-card" data-filename="${attrName}">
                    <span class="file-card-icon">${icon}</span>
                    <span class="file-card-name">${safeName}</span>
                    <span class="file-card-size">${sizeStr}</span>
                </div>`;
            }
            html += '</div>';
        }
        el.innerHTML = html;

        // 删除按钮
        if (msg.roundIndex >= 0) {
            el.dataset.roundIndex = msg.roundIndex;
            const deleteBtn = document.createElement('button');
            deleteBtn.className = 'round-delete-btn';
            deleteBtn.textContent = '✕';
            deleteBtn.title = '删除此轮对话';
            deleteBtn.addEventListener('click', (e) => {
                e.stopPropagation();
                const chatId = window.app?.chatManager?.currentChatId;
                if (chatId && confirm('确定删除此轮对话？')) {
                    window.app.chatManager.deleteRound(chatId, msg.roundIndex);
                }
            });
            el.appendChild(deleteBtn);
        }

        // 文件卡片：内容/图片挂在 JS 属性上，点击时再展示
        const fileList = msg.files || [];
        el.querySelectorAll('.file-card').forEach((card, idx) => {
            const f = fileList[idx] || {};
            card._fileContent = f.content || '';
            card._fileDataUrl = f.data_url || '';
            card.addEventListener('click', () => {
                this.showFileContentModal(
                    card.dataset.filename,
                    card._fileContent || '(空文件)',
                    card._fileDataUrl || '',
                );
            });
        });

        this._addCopyButtons(el);
    },

    /**
     * 增量更新 assistant 消息（思考区 + 正文区）
     * 关键修复：thinking 用 textContent 纯文本更新（不重建 DOM、不强制 open），
     *          尊重用户手动折叠，彻底解决"思考区焊死"。
     */
    updateAssistantMessageDom(el, msg) {
        // 首次构建骨架
        if (!el._built) {
            el.innerHTML = `
                <details class="thinking-block" open>
                    <summary class="thinking-summary">[ 思考中... ]</summary>
                    <div class="thinking-content"></div>
                </details>
                <div class="message-content"></div>`;
            el._built = true;
            const details = el.querySelector('details');
            details.addEventListener('toggle', () => {
                el._userCollapsed = !details.open;
            });
        }

        const details = el.querySelector('details');
        const summary = el.querySelector('.thinking-summary');
        const thinkingDiv = el.querySelector('.thinking-content');
        const contentDiv = el.querySelector('.message-content');

        const hasThinking = !!(msg.thinking && msg.thinking.trim());
        const hasContent = !!(msg.content && msg.content.trim());

        // ── 思考区 ──
        if (hasThinking) {
            summary.textContent = '[ 思考过程 ]';
            details.style.display = '';
            if (thinkingDiv._last !== msg.thinking) {
                thinkingDiv.textContent = msg.thinking;
                thinkingDiv._last = msg.thinking;
            }
        } else if (msg.isStreaming) {
            summary.textContent = '[ 思考中... ]';
            details.style.display = '';
            if (thinkingDiv._last !== null) {
                thinkingDiv.innerHTML = '<span class="thinking-loading">●●●</span>';
                thinkingDiv._last = null;
            }
        } else {
            // 无思考内容且非流式，隐藏思考区
            details.style.display = 'none';
        }

        // open 状态：尊重用户手动折叠，仅在未折叠时跟随流式状态
        if (!el._userCollapsed) {
            details.open = msg.isStreaming || hasThinking;
        }

        // ── 正文区（流式中用纯文本，避免逐 chunk 全量 markdown+高亮导致卡顿）──
        if (hasContent) {
            if (msg.isStreaming) {
                // 纯文本累积，保持换行可见；只在空闲 600ms 后做一次增量 markdown 预览
                if (contentDiv._lastRaw !== msg.content) {
                    contentDiv.textContent = msg.content;
                    contentDiv.style.whiteSpace = 'pre-wrap';
                    contentDiv._lastRaw = msg.content;
                }
                if (contentDiv._mdTimer) clearTimeout(contentDiv._mdTimer);
                contentDiv._mdTimer = setTimeout(() => {
                    contentDiv._mdTimer = null;
                    contentDiv.innerHTML = this.renderMarkdown(msg.content);
                    contentDiv.style.whiteSpace = '';
                    contentDiv._last = msg.content;
                    contentDiv._lastRaw = msg.content;
                    this._addCopyButtons(el);
                }, 600);
            } else {
                if (contentDiv._mdTimer) { clearTimeout(contentDiv._mdTimer); contentDiv._mdTimer = null; }
                if (contentDiv._last !== msg.content) {
                    contentDiv.innerHTML = this.renderMarkdown(msg.content);
                    contentDiv.style.whiteSpace = '';
                    contentDiv._last = msg.content;
                    contentDiv._lastRaw = msg.content;
                    this._addCopyButtons(el);
                }
            }
        } else {
            if (contentDiv._mdTimer) { clearTimeout(contentDiv._mdTimer); contentDiv._mdTimer = null; }
            contentDiv.innerHTML = '';
            contentDiv.textContent = '';
            contentDiv.style.whiteSpace = '';
            contentDiv._last = null;
            contentDiv._lastRaw = null;
        }
    },

    renderMessage(content, role) {
        const messageDiv = document.createElement('div');
        messageDiv.className = `message ${role}`;
        messageDiv.innerHTML = this.renderMarkdown(content || '');
        
        // 为代码块添加复制按钮
        messageDiv.querySelectorAll('pre').forEach(pre => {
            const copyBtn = document.createElement('button');
            copyBtn.className = 'glass-btn copy-btn';
            copyBtn.textContent = '复制';
            copyBtn.onclick = () => {
                const code = pre.querySelector('code').textContent;
                navigator.clipboard.writeText(code);
                copyBtn.textContent = '已复制';
                setTimeout(() => copyBtn.textContent = '复制', 2000);
            };
            pre.appendChild(copyBtn);
        });
        
        return messageDiv;
    },
    
    addMessage(content, role, roundIndex = -1) {
        const messagesDiv = document.getElementById('messages');
        const messageDiv = this.renderMessage(content, role);
        
        // 为用户消息添加删除按钮
        if (role === 'user' && roundIndex >= 0) {
            messageDiv.dataset.roundIndex = roundIndex;
            const deleteBtn = document.createElement('button');
            deleteBtn.className = 'round-delete-btn';
            deleteBtn.textContent = '✕';
            deleteBtn.title = '删除此轮对话';
            deleteBtn.addEventListener('click', (e) => {
                e.stopPropagation();
                const chatId = window.app?.chatManager?.currentChatId;
                if (chatId && confirm('确定删除此轮对话？')) {
                    window.app.chatManager.deleteRound(chatId, roundIndex);
                }
            });
            messageDiv.appendChild(deleteBtn);
        }
        
        messagesDiv.appendChild(messageDiv);
        
        // 滚动到底部（仅当用户贴近底部）
        this.scrollToBottomIfNear();
        
        return messageDiv;
    },
    
    /**
     * 用户消息（含文件附件卡片）
     * @param {string} text - 用户输入的文本
     * @param {Array} files - [{name, size, content}]
     * @param {number} roundIndex
     */
    addUserMessageWithFiles(text, files, roundIndex) {
        const messagesDiv = document.getElementById('messages');
        const messageDiv = document.createElement('div');
        messageDiv.className = 'message user';
        
        let html = '';
        if (text) {
            html += `<div class="message-content">${this.renderMarkdown(text)}</div>`;
        }
        if (files && files.length > 0) {
            html += '<div class="file-cards">';
            for (const f of files) {
                const sizeStr = f.size > 1024 ? `${(f.size/1024).toFixed(1)}KB` : `${f.size}B`;
                const safeName = this.escapeHtml(f.name || '?');
                const attrName = this.escapeAttr(f.name || '?');
                html += `<div class="file-card" data-filename="${attrName}">
                    <span class="file-card-icon">📎</span>
                    <span class="file-card-name">${safeName}</span>
                    <span class="file-card-size">${sizeStr}</span>
                </div>`;
            }
            html += '</div>';
        }
        messageDiv.innerHTML = html;
        
        // 删除按钮
        if (roundIndex >= 0) {
            messageDiv.dataset.roundIndex = roundIndex;
            const deleteBtn = document.createElement('button');
            deleteBtn.className = 'round-delete-btn';
            deleteBtn.textContent = '✕';
            deleteBtn.title = '删除此轮对话';
            deleteBtn.addEventListener('click', (e) => {
                e.stopPropagation();
                const chatId = window.app?.chatManager?.currentChatId;
                if (chatId && confirm('确定删除此轮对话？')) {
                    window.app.chatManager.deleteRound(chatId, roundIndex);
                }
            });
            messageDiv.appendChild(deleteBtn);
        }
        
        // 文件卡片点击 → 弹窗显示内容（内容挂 JS 属性，不内联 DOM）
        const fileContents = (files || []).map(f => f.content || '');
        messageDiv.querySelectorAll('.file-card').forEach((card, idx) => {
            card._fileContent = fileContents[idx] || '';
            card.addEventListener('click', () => {
                this.showFileContentModal(card.dataset.filename, card._fileContent || '(空文件)');
            });
        });
        
        messagesDiv.appendChild(messageDiv);
        
        this.scrollToBottomIfNear();
        
        return messageDiv;
    },
    
    /**
     * 显示文件附件内容弹窗
     */
    showFileContentModal(filename, content, dataUrl = '') {
        let modal = document.getElementById('file-content-modal');
        if (!modal) {
            // 动态创建弹窗
            modal = document.createElement('div');
            modal.id = 'file-content-modal';
            modal.className = 'tool-modal-overlay';
            modal.innerHTML = `
                <div class="tool-modal-box" style="max-width:800px;">
                    <div class="tool-modal-header">
                        <span id="file-modal-title">📎 文件</span>
                        <button class="tool-modal-close file-modal-close">×</button>
                    </div>
                    <div id="file-modal-body" class="tool-modal-body" style="max-height:70vh;overflow-y:auto;"></div>
                </div>`;
            document.body.appendChild(modal);
            
            // 关闭事件
            modal.querySelector('.file-modal-close').addEventListener('click', () => {
                modal.style.display = 'none';
            });
            modal.addEventListener('click', (e) => {
                if (e.target === modal) modal.style.display = 'none';
            });
        }
        
        const title = modal.querySelector('#file-modal-title');
        const body = modal.querySelector('#file-modal-body');
        title.textContent = `📎 ${filename}`;
        if (dataUrl && String(dataUrl).startsWith('data:image/')) {
            body.innerHTML = `<img alt="${this.escapeAttr(filename)}"
                style="max-width:100%;height:auto;display:block;margin:0 auto;border-radius:8px;"
                src="${this.escapeAttr(dataUrl)}">`;
        } else {
            body.innerHTML = `<pre class="file-content-pre">${this.escapeHtml(content || '(空文件)')}</pre>`;
        }
        modal.style.display = 'flex';
    },
    
    updateMessage(messageDiv, newContent) {
        messageDiv.innerHTML = this.renderMarkdown(newContent || '');
        
        // 重新添加复制按钮
        messageDiv.querySelectorAll('pre').forEach(pre => {
            const copyBtn = document.createElement('button');
            copyBtn.className = 'glass-btn copy-btn';
            copyBtn.textContent = '复制';
            copyBtn.onclick = () => {
                const code = pre.querySelector('code').textContent;
                navigator.clipboard.writeText(code);
                copyBtn.textContent = '已复制';
                setTimeout(() => copyBtn.textContent = '复制', 2000);
            };
            pre.appendChild(copyBtn);
        });
        
        // 滚动到底部（仅当用户贴近底部）
        this.scrollToBottomIfNear();
    },
    
    /**
     * 更新消息（带思考内容折叠）
     */
    updateMessageWithThinking(messageDiv, thinkingText, contentText, isStillThinking) {
        let html = '';
        
        // 思考内容折叠区
        if (thinkingText) {
            const openAttr = isStillThinking ? ' open' : '';
            const statusLabel = isStillThinking ? '[ 思考中... ]' : '[ 思考过程 ]';
            const escapedThinking = this.renderMarkdown(thinkingText);
            html += `<details class="thinking-block"${openAttr}>
                <summary class="thinking-summary">${statusLabel}</summary>
                <div class="thinking-content">${escapedThinking}</div>
            </details>`;
        } else if (isStillThinking) {
            // 还没收到任何内容，显示思考中指示器
            html += `<details class="thinking-block" open>
                <summary class="thinking-summary">[ 思考中... ]</summary>
                <div class="thinking-content"><span class="thinking-loading">●●●</span></div>
            </details>`;
        }
        
        // 正文内容
        if (contentText) {
            html += `<div class="message-content">${this.renderMarkdown(contentText)}</div>`;
        }
        
        messageDiv.innerHTML = html;
        
        // 为代码块添加复制按钮
        messageDiv.querySelectorAll('pre').forEach(pre => {
            const copyBtn = document.createElement('button');
            copyBtn.className = 'glass-btn copy-btn';
            copyBtn.textContent = '复制';
            copyBtn.onclick = () => {
                const code = pre.querySelector('code').textContent;
                navigator.clipboard.writeText(code);
                copyBtn.textContent = '已复制';
                setTimeout(() => copyBtn.textContent = '复制', 2000);
            };
            pre.appendChild(copyBtn);
        });
        
        // 滚动到底部（仅当用户贴近底部）
        this.scrollToBottomIfNear();
    }
};
