/**
 * YOderApp - 对话列表 / 记忆模块（mixins）
 * 通过 Object.assign 挂载到 YOderApp.prototype
 */
export const chatListMixin = {
    /**
     * 加载对话记忆概括
     */
    async loadMemory(chatId) {
        const panel = document.getElementById('summary-panel');
        if (!chatId) {
            panel.innerHTML = '<div class="empty-state"><span>💭</span><p>暂无记忆概括</p></div>';
            return;
        }
        
        try {
            const response = await fetch(`/api/chats/${chatId}/memory`);
            if (!response.ok) return;
            const data = await response.json();
            
            this.uiManager.renderMemoryPanel(data);
        } catch (error) {
            console.error('加载记忆失败:', error);
        }
    },
    
    /**
     * 加载对话列表到侧边栏
     */
    async loadChatList() {
        try {
            const response = await fetch('/api/chats');
            const chats = await response.json();
            this.renderChatList(chats);
        } catch (error) {
            console.error('加载对话列表失败:', error);
        }
    },
    
    /**
     * 渲染对话列表
     */
    renderChatList(chats) {
        const chatListDiv = document.getElementById('chat-list');
        if (!chats || chats.length === 0) {
            chatListDiv.innerHTML = '<div class="empty-state"><span>💬</span><p>暂无对话</p></div>';
            return;
        }
        
        chatListDiv.innerHTML = chats.map(chat => `
            <div class="chat-item ${chat.id === this.chatManager.currentChatId ? 'active' : ''}" data-chat-id="${this.uiManager.escapeAttr(chat.id)}">
                <span class="chat-item-name">${this.uiManager.escapeHtml(chat.name)}</span>
                <div class="chat-item-actions">
                    <button class="chat-action-btn rename-btn" data-chat-id="${this.uiManager.escapeAttr(chat.id)}" title="重命名">✏</button>
                    <button class="chat-action-btn delete-btn" data-chat-id="${this.uiManager.escapeAttr(chat.id)}" title="删除">🗑</button>
                </div>
            </div>
        `).join('');
        
        // 绑定点击切换事件
        chatListDiv.querySelectorAll('.chat-item').forEach(item => {
            item.addEventListener('click', (e) => {
                // 点击按钮时不切换对话
                if (e.target.closest('.chat-action-btn')) return;
                const chatId = item.dataset.chatId;
                this.chatManager.switchChat(chatId);
                chatListDiv.querySelectorAll('.chat-item').forEach(i => i.classList.remove('active'));
                item.classList.add('active');
            });
        });
        
        // 绑定重命名按钮
        chatListDiv.querySelectorAll('.rename-btn').forEach(btn => {
            btn.addEventListener('click', (e) => {
                e.stopPropagation();
                const chatId = btn.dataset.chatId;
                const item = btn.closest('.chat-item');
                const nameSpan = item.querySelector('.chat-item-name');
                const oldName = nameSpan.textContent;
                
                // 替换为输入框
                const input = document.createElement('input');
                input.type = 'text';
                input.className = 'chat-rename-input';
                input.value = oldName;
                nameSpan.replaceWith(input);
                input.focus();
                input.select();
                
                const finishRename = async () => {
                    const newName = input.value.trim() || oldName;
                    if (newName !== oldName) {
                        await this.chatManager.renameChat(chatId, newName);
                    } else {
                        // 恢复原名称显示
                        const span = document.createElement('span');
                        span.className = 'chat-item-name';
                        span.textContent = oldName;
                        input.replaceWith(span);
                    }
                };
                
                input.addEventListener('blur', finishRename);
                input.addEventListener('keydown', (e) => {
                    if (e.key === 'Enter') {
                        e.preventDefault();
                        input.blur();
                    }
                    if (e.key === 'Escape') {
                        input.value = oldName;
                        input.blur();
                    }
                });
            });
        });
        
        // 绑定删除按钮
        chatListDiv.querySelectorAll('.delete-btn').forEach(btn => {
            btn.addEventListener('click', async (e) => {
                e.stopPropagation();
                const chatId = btn.dataset.chatId;
                if (confirm('确定删除此对话？删除后不可恢复。')) {
                    await this.chatManager.deleteChat(chatId);
                }
            });
        });

        // 列表重绘后同步“待确认”白点（若有对话正等待确认）
        if (this.uiManager && typeof this.uiManager._refreshConfirmDots === 'function') {
            this.uiManager._refreshConfirmDots();
        }
    }
};
