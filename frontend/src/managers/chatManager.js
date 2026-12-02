/**
 * 对话管理器（重构版）
 *
 * 架构：
 *   - 数据层 chatStates: 每个 chat 独立存储 messages / toolRecords
 *   - 任务层 activeTasks: 每次流式生成一个独立 task（taskId + abortController）
 *   - 视图层：只渲染 activeChatId 对应的数据，流式回调仅更新数据，不直接操作 DOM
 *
 * 关键特性：
 *   - 多 chat 可并发生成，互不干扰（切走不中断，切回看进度）
 *   - 工具记录按 chat 隔离，不串行
 *   - 流式时禁止重复发消息
 */
export class ChatManager {
    constructor(configManager, uiManager) {
        this.configManager = configManager;
        this.uiManager = uiManager;

        // 数据层：chatId -> { messages: [], toolRecords: [], loaded: bool }
        this.chatStates = new Map();

        // 任务层：taskId -> { taskId, chatId, abortController, status }
        this.activeTasks = new Map();

        // 视图层：当前显示的 chat
        this._activeChatId = localStorage.getItem('lastChatId') || null;

        // 渲染节流
        this._renderTimer = null;
        this._lastRenderTime = 0;
        this._stopTimeout = null;
    }

    get currentChatId() {
        return this._activeChatId;
    }

    set currentChatId(val) {
        this._activeChatId = val;
        if (val) {
            localStorage.setItem('lastChatId', val);
        } else {
            localStorage.removeItem('lastChatId');
        }
    }

    // ─────────────────────────────────────────────
    // 工具方法
    // ─────────────────────────────────────────────

    _genId() {
        if (window.crypto && crypto.randomUUID) {
            return crypto.randomUUID();
        }
        return 'id_' + Date.now() + '_' + Math.random().toString(36).slice(2, 10);
    }

    _getState(chatId) {
        if (!this.chatStates.has(chatId)) {
            this.chatStates.set(chatId, { messages: [], toolRecords: [], todolist: [], loaded: false });
        }
        return this.chatStates.get(chatId);
    }

    /** 该 chat 是否有正在运行的任务 */
    isChatStreaming(chatId) {
        for (const t of this.activeTasks.values()) {
            if (t.chatId === chatId && t.status === 'running') return true;
        }
        return false;
    }

    _getActiveTask(chatId) {
        for (const t of this.activeTasks.values()) {
            if (t.chatId === chatId && t.status === 'running') return t;
        }
        return null;
    }

    // ─────────────────────────────────────────────
    // 视图渲染（数据 -> DOM 投影）
    // ─────────────────────────────────────────────

    _renderActiveChatNow() {
        const chatId = this._activeChatId;
        if (!chatId) return;
        const state = this._getState(chatId);
        this.uiManager.syncMessages(state.messages);
        this.uiManager.syncToolRecords(state.toolRecords);
        this._lastRenderTime = performance.now();
    }

    _scheduleRender(chatId) {
        // 只渲染当前显示的 chat，后台 chat 仅更新数据
        if (chatId !== this._activeChatId) return;
        const now = performance.now();
        if (now - this._lastRenderTime >= 60) {
            this._renderActiveChatNow();
        } else if (!this._renderTimer) {
            this._renderTimer = setTimeout(() => {
                this._renderTimer = null;
                this._renderActiveChatNow();
            }, 60 - (now - this._lastRenderTime));
        }
    }

    _updateButtons() {
        const chatId = this._activeChatId;
        const streaming = this.isChatStreaming(chatId);
        const sendBtn = document.getElementById('send-btn');
        const stopBtn = document.getElementById('stop-btn');
        if (sendBtn) sendBtn.style.display = streaming ? 'none' : '';
        if (stopBtn) stopBtn.style.display = streaming ? '' : 'none';
        // 输入框禁用态（流式时禁止发消息）
        const input = document.getElementById('message-input');
        if (input) input.disabled = streaming;
    }

    // ─────────────────────────────────────────────
    // 对话 CRUD
    // ─────────────────────────────────────────────

    async createNewChat() {
        try {
            const response = await fetch('/api/chats', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ name: '新对话' })
            });
            const data = await response.json();
            this.currentChatId = data.chat_id;

            // 初始化空的 state
            const state = this._getState(data.chat_id);
            state.messages = [];
            state.toolRecords = [];
            state.todolist = [];
            state.loaded = true;

            // 渲染空视图
            this.uiManager.resetChatView();
            this._updateButtons();

            // 新对话不继承上一个对话的工作目录/附件，避免 AI 越权访问旧项目
            if (window.app) {
                window.app.loadedFolder = '';
                window.app.pendingFiles = [];
                const pathInput = document.getElementById('file-path-input');
                if (pathInput) pathInput.value = '';
                const fileList = document.getElementById('file-list');
                if (fileList) fileList.innerHTML = '';
                if (typeof window.app.renderPendingFiles === 'function') {
                    window.app.renderPendingFiles();
                }
            }

            // 新建对话后收起其它对话的确认弹窗（其确认仍保留在队列，切回该对话时再显示）
            this.uiManager.refreshConfirmForChat(data.chat_id);

            if (window.app) window.app.loadChatList();
            console.log('新建对话成功:', data);
        } catch (error) {
            console.error('新建对话失败:', error);
        }
    }

    /**
     * 切换到已有对话（只切视图，不中断任何任务）
     */
    async switchChat(chatId) {
        this.currentChatId = chatId;
        const state = this._getState(chatId);

        // 首次加载历史（之后切换直接用内存数据，后台流式内容也在其中）
        if (!state.loaded) {
            await this._loadHistory(chatId);
        }

        // 重置视图并渲染目标 chat
        this.uiManager.resetChatView();
        this.uiManager.syncMessages(state.messages);
        this.uiManager.syncToolRecords(state.toolRecords);
        this.uiManager.showTodolist(state.todolist || []);
        this._updateButtons();

        // 加载已保存的文件列表
        if (window.app) window.app.loadSavedFiles(chatId);

        // 加载记忆概括
        if (window.app) window.app.loadMemory(chatId);

        // 切换后刷新确认弹窗：若目标对话有待确认则立即渲染，否则收起其它对话的弹窗
        this.uiManager.refreshConfirmForChat(chatId);
    }

    /**
     * 从后端加载历史，转换为前端数据模型
     */
    async _loadHistory(chatId) {
        const state = this._getState(chatId);
        state.messages = [];
        state.toolRecords = [];

        try {
            const response = await fetch(`/api/chats/${chatId}/history`);
            if (!response.ok) {
                state.loaded = true;
                return;
            }
            const raw = await response.json();

            let roundIdx = 0;
            for (let i = 0; i < raw.length; i++) {
                const m = raw[i];
                if (m.role === 'user') {
                    const files = (m.files_full || m.files || []).map(f => ({
                        name: f.name || '?',
                        size: f.size || 0,
                        kind: f.kind || 'text',
                        mime: f.mime || '',
                        content: f.content || '',
                        data_url: f.data_url || '',
                    }));
                    state.messages.push({
                        id: this._genId(),
                        role: 'user',
                        roundIndex: roundIdx,
                        text: m.content || '',
                        files: files,
                        isStreaming: false,
                    });
                    roundIdx++;
                } else if (m.role === 'assistant') {
                    const thinking = m.thinking || '';
                    const content = m.content || '';
                    const hasToolCalls = m.tool_calls && m.tool_calls.length > 0;

                    if (hasToolCalls) {
                        // 工具记录：每轮工具调用的 thinking/content 快照存入侧边栏
                        // 同一 assistant 消息多个 tool_call 时，上下文只放第一条，避免重复刷屏
                        const toolResults = new Map();
                        let j = i + 1;
                        while (j < raw.length && raw[j].role === 'tool') {
                            if (raw[j].tool_call_id) toolResults.set(raw[j].tool_call_id, raw[j]);
                            j++;
                        }
                        let firstInMsg = true;
                        for (const tc of m.tool_calls) {
                            const fn = tc.function || {};
                            const toolResult = toolResults.get(tc.id);
                            let resultContent = toolResult ? (toolResult.content || '') : '';
                            if (resultContent.length > 10000) {
                                resultContent = resultContent.slice(0, 10000) + '\n...(结果过长，已截断)';
                            }
                            state.toolRecords.push({
                                id: this._genId(),
                                toolCallId: tc.id || '',
                                name: fn.name || 'unknown',
                                args: fn.arguments || '',
                                thinking: firstInMsg ? thinking : '',
                                content: firstInMsg ? content : '',
                                result: resultContent,
                            });
                            firstInMsg = false;
                        }
                        // 有工具调用时，thinking 已在侧边栏，气泡只显示 content
                        if (content) {
                            state.messages.push({
                                id: this._genId(),
                                role: 'assistant',
                                thinking: '',
                                content: content,
                                isStreaming: false,
                            });
                        }
                    } else {
                        // 无工具调用：正常气泡（含 thinking + content）
                        state.messages.push({
                            id: this._genId(),
                            role: 'assistant',
                            thinking: thinking,
                            content: content,
                            isStreaming: false,
                        });
                    }
                }
                // role === 'tool' 的消息已合并到 toolRecords，不单独渲染
            }

            // 恢复该对话的 TODOLIST 进度
            try {
                const todoResp = await fetch(`/api/chats/${encodeURIComponent(chatId)}/todos`);
                if (todoResp.ok) {
                    const todoData = await todoResp.json();
                    state.todolist = Array.isArray(todoData.tasks) ? todoData.tasks : [];
                }
            } catch (_e) {
                state.todolist = [];
            }
            state.loaded = true;
        } catch (error) {
            console.error('加载对话历史失败:', error);
            state.loaded = true;
        }
    }

    // ─────────────────────────────────────────────
    // 发送消息（创建独立任务）
    // ─────────────────────────────────────────────

    getDisabledTools() {
        const toolConfig = this.uiManager.getToolConfig();
        const disabled = [];
        for (const section of toolConfig) {
            for (const tool of section.tools) {
                if (!this.uiManager.isToolEnabled(tool.id)) {
                    disabled.push(tool.id);
                }
            }
        }
        return disabled;
    }

    async sendMessage(message, files = [], loadedFolder = '') {
        const chatId = this._activeChatId;
        if (!chatId) {
            await this.createNewChat();
            return this.sendMessage(message, files, loadedFolder);
        }

        // 守卫：该 chat 已有活跃任务，禁止重复发送
        if (this.isChatStreaming(chatId)) {
            alert('该对话正在生成中，请等待完成或先停止');
            return;
        }

        // 发送前自动刷新文件列表并保存路径
        if (loadedFolder || window.app?.loadedFolder) {
            await window.app?.refreshFolderSilently();
            await window.app?.saveFilesToRecord();
        }

        const state = this._getState(chatId);

        // 构建发送给后端的数据
        let backendFiles = [];
        if (files.length > 0) {
            backendFiles = files.map(f => ({
                name: f.name,
                size: f.size,
                kind: f.kind || 'text',
                mime: f.mime || '',
                content: f.content || '',
                data_url: f.data_url || '',
            }));
        }

        // 数据层：添加用户消息
        const userMsg = {
            id: this._genId(),
            role: 'user',
            roundIndex: state.messages.filter(m => m.role === 'user').length,
            text: message,
            files: files.map(f => ({
                name: f.name,
                size: f.size,
                kind: f.kind || 'text',
                mime: f.mime || '',
                content: f.content || '',
                data_url: f.data_url || '',
            })),
            isStreaming: false,
        };
        state.messages.push(userMsg);

        // 数据层：预创建 assistant 消息（流式累积）
        const assistantMsg = {
            id: this._genId(),
            role: 'assistant',
            thinking: '',
            content: '',
            isStreaming: true,
        };
        state.messages.push(assistantMsg);

        // 任务层：创建独立任务（先登记任务，再切按钮，停止按钮才会正确显示）
        const taskId = this._genId();
        const abortController = new AbortController();
        const task = { taskId, chatId, abortController, status: 'running' };
        this.activeTasks.set(taskId, task);

        // 视图层：渲染 + 更新按钮（此时 isChatStreaming=true → 显示停止按钮）
        this.uiManager.syncMessages(state.messages);
        this._updateButtons();

        try {
            const disabledTools = this.getDisabledTools();
            const response = await fetch('/api/chat', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    chat_id: chatId,
                    message: message,
                    files: backendFiles,
                    tools_enabled: this.configManager.get('tools_enabled') !== false,
                    disabled_tools: disabledTools,
                    loaded_folder: loadedFolder || ''
                }),
                signal: abortController.signal
            });

            if (!response.ok || !response.body) {
                const detail = await response.text().catch(() => '');
                throw new Error(`服务端返回错误 (${response.status}) ${detail.slice(0, 300)}`);
            }

            await this._consumeStream(task, response, assistantMsg);
        } catch (error) {
            if (error.name === 'AbortError') {
                console.log('AI输出已停止');
            } else if (error && error._disconnected) {
                // 断连：保留已收到的部分内容，追加提示
                console.error('连接断开:', error);
                assistantMsg.isStreaming = false;
                const tail = (assistantMsg.content || '').trim() ? '\n\n> ⚠️ 连接已断开，未完成的内容未保存。刷新后将显示已保存的历史。' : '';
                assistantMsg.content += tail;
                if (!assistantMsg.content.trim()) {
                    assistantMsg.content = '⚠️ 发送失败：连接中断，请重试';
                }
            } else {
                console.error('发送消息失败:', error);
                // 保留已流出的部分内容；完全为空才替换为错误提示
                const hasPartial = !!(assistantMsg.content && assistantMsg.content.trim())
                    || !!(assistantMsg.thinking && assistantMsg.thinking.trim());
                if (hasPartial) {
                    assistantMsg.isStreaming = false;
                    assistantMsg.content += '\n\n> ⚠️ 发送中断（请重试）';
                } else {
                    const idx = state.messages.indexOf(assistantMsg);
                    if (idx >= 0) state.messages.splice(idx, 1);
                    state.messages.push({
                        id: this._genId(),
                        role: 'assistant',
                        thinking: '',
                        content: '发送失败,请重试',
                        isStreaming: false,
                    });
                }
            }
        } finally {
            task.status = 'done';
            if (task.stopTimeout) clearTimeout(task.stopTimeout);
            this.activeTasks.delete(taskId);
            assistantMsg.isStreaming = false;
            this.uiManager.closeToolConfirm(task.chatId, true);

            // 清理完全空的 assistant 消息（工具轮可能产生无思考无正文的空气泡）
            state.messages = state.messages.filter(m => {
                if (m.role === 'assistant') {
                    return (m.thinking && m.thinking.trim()) || (m.content && m.content.trim());
                }
                return true; // user 消息保留
            });

            this._updateButtons();
            // 最终渲染（仅当前 chat）
            if (chatId === this._activeChatId) {
                this._renderActiveChatNow();
            }
        }
    }

    _newAssistantMsg(state) {
        const msg = {
            id: this._genId(),
            role: 'assistant',
            thinking: '',
            content: '',
            isStreaming: true,
        };
        state.messages.push(msg);
        return msg;
    }

    /**
     * 流式消费：只更新数据模型，不直接操作 DOM
     * 协议标记：\x01=thinking \x02=content \x03=tool_call \x04=tool_result \x05=用户确认 \x07=TODOLIST
     */
    async _consumeStream(task, response, firstAssistantMsg) {
        const state = this._getState(task.chatId);
        const reader = response.body.getReader();
        const decoder = new TextDecoder();
        let rawStream = '';

        let currentAssistant = firstAssistantMsg;
        let needNewBubble = false;
        // 同一轮里可能有多个并行工具调用：thinking/content 快照只给第一条，
        // 避免第二条重复展示同一段上下文。
        let toolStepSnapshotted = false;

        try {
            while (true) {
                let read;
                try {
                    read = await reader.read();
                } catch (e) {
                    // 网络断开/服务端关闭（非用户停止）
                    if (task.abortController.signal.aborted) throw e;
                    const err = new Error('连接断开');
                    err._disconnected = true;
                    throw err;
                }
                if (read.done) break;

                const chunk = decoder.decode(read.value, { stream: true });
                rawStream += chunk;
                const lines = rawStream.split(/(?=\x01|\x02|\x03|\x04|\x05|\x07)/);
                rawStream = lines.pop() || '';

                // [修复] 若末尾是完整的 JSON 协议事件(\x03/\x04/\x05/\x07)，不得滞留到"有下一段数据"才处理。
                //        否则后端在 \x05 处阻塞等待用户确认、不再产生新数据时，确认弹窗将永不出现。
                if (rawStream && /^[\x03\x04\x05\x07]/.test(rawStream)) {
                    try {
                        JSON.parse(rawStream.slice(1));
                        lines.push(rawStream);
                        rawStream = '';
                    } catch (_e) {
                        // JSON 解析失败 = 确实是半包，保留等待下一段数据拼接后再判定
                    }
                }

                for (const line of lines) {
                    if (!line) continue;

                    if (line.startsWith('\x01')) {
                        if (needNewBubble) { currentAssistant = this._newAssistantMsg(state); needNewBubble = false; toolStepSnapshotted = false; }
                        currentAssistant.thinking += line.slice(1);
                        currentAssistant.isStreaming = true;
                    } else if (line.startsWith('\x02')) {
                        if (needNewBubble) { currentAssistant = this._newAssistantMsg(state); needNewBubble = false; toolStepSnapshotted = false; }
                        currentAssistant.content += line.slice(1);
                        currentAssistant.isStreaming = true;
                    } else if (line.startsWith('\x03')) {
                        // 工具调用：快照存入侧边栏（记录 toolCallId 供结果精确配对）
                        currentAssistant.isStreaming = false;
                        try {
                            const tc = JSON.parse(line.slice(1));
                            state.toolRecords.push({
                                id: this._genId(),
                                toolCallId: tc.id || '',
                                name: tc.name || 'unknown',
                                args: tc.arguments || '',
                                thinking: toolStepSnapshotted ? '' : currentAssistant.thinking,
                                content: toolStepSnapshotted ? '' : currentAssistant.content,
                                result: '',
                            });
                            toolStepSnapshotted = true;
                            // 当前气泡已结束：不在这里清理气泡，等整轮结束由 sendMessage 过滤空气泡
                        } catch (e) {
                            console.error('解析工具调用失败:', e);
                        }
                        needNewBubble = true;
                    } else if (line.startsWith('\x04')) {
                        // 工具结果：按 tool_call_id 精确回填，找不到时回退到最后一条
                        try {
                            const tr = JSON.parse(line.slice(1));
                            const target = state.toolRecords.find(r => r.toolCallId && r.toolCallId === (tr.id || ''))
                                || state.toolRecords[state.toolRecords.length - 1];
                            if (target) target.result = tr.content || '';
                        } catch (e) {
                            console.error('解析工具结果失败:', e);
                        }
                    } else if (line.startsWith('\x05')) {
                        // 用户确认：弹窗等待用户决策，再把决策回传后端（服务端此时阻塞等待）
                        let reqId = '';
                        try {
                            const req = JSON.parse(line.slice(1));
                            reqId = req.req_id || '';
                            const decision = await this.uiManager.askToolConfirm(task.chatId, req) || { action: 'reject' };
                            const payload = {
                                req_id: reqId,
                                action: decision.action || 'reject',
                                timeout_seconds: (decision.timeout_seconds != null) ? decision.timeout_seconds : null,
                                remember: decision.remember || '',
                                reason: decision.reason || ''
                            };
                            await fetch('/api/chat/confirm', {
                                method: 'POST',
                                headers: { 'Content-Type': 'application/json' },
                                body: JSON.stringify(payload)
                            }).catch(e => console.error('回传确认结果失败:', e));
                        } catch (e) {
                            // 弹窗/解析异常时按拒绝处理，避免服务端一直等待
                            console.error('处理用户确认失败:', e);
                            if (!reqId) {
                                try { reqId = (JSON.parse(line.slice(1)) || {}).req_id || ''; } catch (_) {}
                            }
                            await fetch('/api/chat/confirm', {
                                method: 'POST',
                                headers: { 'Content-Type': 'application/json' },
                                body: JSON.stringify({ req_id: reqId, action: 'reject' })
                            }).catch(() => {});
                        }
                    } else if (line.startsWith('\x07')) {
                        // TODOLIST 进度更新
                        try {
                            const todo = JSON.parse(line.slice(1));
                            state.todolist = Array.isArray(todo.tasks) ? todo.tasks : [];
                            if (task.chatId === this._activeChatId) {
                                this.uiManager.showTodolist(state.todolist);
                            }
                        } catch (e) {
                            console.error('解析 TODOLIST 失败:', e);
                        }
                    } else {
                        if (needNewBubble) { currentAssistant = this._newAssistantMsg(state); needNewBubble = false; toolStepSnapshotted = false; }
                        currentAssistant.content += line;
                        currentAssistant.isStreaming = true;
                    }
                }

                this._scheduleRender(task.chatId);
            }
        } finally {
            try { await reader.cancel(); } catch (_) { /* 已结束 */ }
            // 流异常结束/断连时，挂起的确认必须按“拒绝”释放，绝不能默认放行
            this.uiManager.closeToolConfirm(task.chatId, true);
        }

        // 处理剩余的原始流（修复：\x04 工具结果滞留时正确回填，不再被当正文拼入污染气泡）
        if (rawStream) {
            if (needNewBubble) { currentAssistant = this._newAssistantMsg(state); needNewBubble = false; toolStepSnapshotted = false; }
            if (rawStream.startsWith('\x03') || rawStream.startsWith('\x04') || rawStream.startsWith('\x05') || rawStream.startsWith('\x07')) {
                try {
                    const ev = JSON.parse(rawStream.slice(1));
                    if (rawStream.startsWith('\x04')) {
                        const target = state.toolRecords.find(r => r.toolCallId && r.toolCallId === (ev.id || ''))
                            || state.toolRecords[state.toolRecords.length - 1];
                        if (target) target.result = ev.content || '';
                    } else {
                        console.warn('流结束时仍残留未处理的协议事件，已忽略:', rawStream.slice(0, 120));
                    }
                } catch (_e) {
                    // 结束时的半包 JSON：丢弃，避免污染正文
                    console.warn('流结束残留无法解析的协议数据，已丢弃:', rawStream.slice(0, 60));
                }
            } else if (rawStream.startsWith('\x01')) {
                currentAssistant.thinking += rawStream.slice(1);
            } else if (rawStream.startsWith('\x02')) {
                currentAssistant.content += rawStream.slice(1);
            } else {
                currentAssistant.content += rawStream;
            }
        }

        currentAssistant.isStreaming = false;
    }

    // ─────────────────────────────────────────────
    // 停止生成
    // ─────────────────────────────────────────────

    async stopGeneration() {
        const chatId = this._activeChatId;
        if (!chatId) return;
        const task = this._getActiveTask(chatId);
        if (!task) return;

        // 后端设置停止标志
        try {
            await fetch(`/api/chat/stop?chat_id=${encodeURIComponent(chatId)}`, {
                method: 'POST'
            });
        } catch (e) {
            console.error('发送停止信号失败:', e);
        }

        // 关闭当前对话挂起的确认弹窗（视为拒绝），让流尽快感知停止；其它对话的确认不受影响
        this.uiManager.closeToolConfirm(chatId, true);

        // 安全超时（任务级，避免多 chat 并发时互相覆盖）：若后端 15 秒内未自然结束，强制断开
        if (task.stopTimeout) clearTimeout(task.stopTimeout);
        task.stopTimeout = setTimeout(() => {
            if (this.activeTasks.has(task.taskId)) {
                task.abortController.abort();
            }
        }, 15000);

        this._updateButtons();
    }

    // ─────────────────────────────────────────────
    // 重命名 / 删除
    // ─────────────────────────────────────────────

    async renameChat(chatId, newName) {
        try {
            const response = await fetch(`/api/chats/${chatId}`, {
                method: 'PATCH',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ name: newName })
            });
            if (response.ok && window.app) window.app.loadChatList();
        } catch (error) {
            console.error('重命名对话失败:', error);
        }
    }

    async deleteChat(chatId) {
        // 先终止该 chat 的所有活跃任务，清理数据
        for (const [taskId, task] of this.activeTasks) {
            if (task.chatId === chatId) {
                task.abortController.abort();
                this.activeTasks.delete(taskId);
            }
        }
        // 释放该对话可能挂起的确认等待（resolve reject，避免协程悬挂）
        this.uiManager.closeToolConfirm(chatId, true);
        this.chatStates.delete(chatId);

        try {
            await fetch(`/api/chats/${chatId}`, { method: 'DELETE' });
        } catch (error) {
            console.error('删除对话失败:', error);
        }

        // 如果删除的是当前对话，清空视图
        if (this._activeChatId === chatId) {
            this.currentChatId = null;
            this.uiManager.resetChatView();
            if (window.app) {
                window.app.loadedFolder = '';
                const pathInput = document.getElementById('file-path-input');
                if (pathInput) pathInput.value = '';
                const fileList = document.getElementById('file-list');
                if (fileList) fileList.innerHTML = '';
            }
        }
        this._updateButtons();
        if (window.app) window.app.loadChatList();
    }

    /**
     * 删除指定轮次的对话
     */
    async deleteRound(chatId, roundIndex) {
        try {
            const response = await fetch(`/api/chats/${chatId}/round/${roundIndex}`, {
                method: 'DELETE'
            });
            if (response.ok) {
                // 重新加载该 chat 历史
                const state = this._getState(chatId);
                state.loaded = false;
                if (this._activeChatId === chatId) {
                    await this.switchChat(chatId);
                }
                if (window.app) window.app.loadMemory(chatId);
            }
        } catch (error) {
            console.error('删除轮次失败:', error);
        }
    }

    /**
     * HTML 转义工具（供外部使用）
     */
    escapeHtml(str) {
        const div = document.createElement('div');
        div.textContent = str;
        return div.innerHTML;
    }
}
