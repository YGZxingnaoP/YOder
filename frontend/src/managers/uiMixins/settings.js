/**
 * UIManager - 设置弹窗模块（mixins）
 * 通过 Object.assign 挂载到 UIManager.prototype
 *
 * 平台 / 模型下拉来自后端 /api/platforms，新增 Google Gemini 后无需再改多处硬编码。
 */
export const settingsMixin = {
    showSettingsModal(type) {
        const modal = document.getElementById('settings-modal');
        const title = document.getElementById('modal-title');
        const body = document.getElementById('modal-body');

        switch (type) {
            case 'global':
                title.textContent = '全局设置';
                body.innerHTML = this.renderGlobalSettings();
                this.bindGlobalSettingsEvents();
                break;
            case 'chat':
                title.textContent = '对话设置';
                body.innerHTML = this.renderChatSettings();
                this.bindChatSettingsEvents();
                break;
            case 'web_search':
                title.textContent = '联网搜索设置';
                body.innerHTML = this.renderWebSearchSettings();
                break;
            case 'web_browse':
                title.textContent = '网页分析设置';
                body.innerHTML = this.renderWebBrowseSettings();
                this.bindWebBrowseEvents();
                break;
            case 'toolbox':
                title.textContent = '工具箱';
                this.loadAndRenderToolbox(body);
                break;
        }

        modal.style.display = 'flex';
    },

    _platforms() {
        const list = this.configManager?.platforms || [];
        return list.length ? list : [
            { id: '阿里', label: '阿里通义千问', default_model: 'qwen-max', models: ['qwen-max'] },
            { id: 'Google', label: 'Google Gemini', default_model: 'gemini-4-argon', models: ['gemini-4-argon'], native_gemini: true },
        ];
    },

    _modelDatalist(id, models) {
        const options = (models || []).map(m =>
            `<option value="${this.escapeAttr(m)}"></option>`).join('');
        return `<datalist id="${id}">${options}</datalist>`;
    },

    // ═══════════════════════════════════════════
    // 全局设置
    // ═══════════════════════════════════════════

    renderGlobalSettings() {
        const currentPlatform = this.configManager.get('platform') || '阿里';
        const platforms = this._platforms();
        const current = platforms.find(p => p.id === currentPlatform) || platforms[0];
        const googleMode = this.configManager.get('google_api_mode') || 'native';
        const tempRaw = Number(this.configManager.get('temperature'));
        const temperature = Number.isFinite(tempRaw) ? tempRaw : 0.7;

        const apiKeysHtml = platforms.map(p => {
            const key = this.configManager.getApiKey(p.id);
            const isCurrent = (p.id === currentPlatform);
            return `
                <div class="form-group api-key-group" data-platform="${this.escapeAttr(p.id)}" style="${isCurrent ? '' : 'opacity: 0.6;'}">
                    <label>${this.escapeHtml(p.label)} API Key ${isCurrent ? '（当前）' : ''}</label>
                    <input type="password" class="api-key-input" data-platform="${this.escapeAttr(p.id)}"
                           value="${this.escapeAttr(key)}"
                           placeholder="${this.escapeAttr(p.api_key_hint || ('输入 ' + p.label + ' 的 API Key'))}">
                </div>
            `;
        }).join('');

        return `
            <div class="settings-form">
                <div class="form-group">
                    <label>当前使用平台</label>
                    <select id="global-platform-select">
                        ${platforms.map(p => `<option value="${this.escapeAttr(p.id)}" ${p.id === currentPlatform ? 'selected' : ''}>${this.escapeHtml(p.label)}</option>`).join('')}
                    </select>
                    <small>Google 平台默认使用原生 Gemini API，优先适配 Gemini 4（gemini-4-argon / carbon / hydrogen）。</small>
                </div>
                ${apiKeysHtml}
                <div class="form-group" id="google-mode-group" style="${currentPlatform === 'Google' ? '' : 'display:none;'}">
                    <label>Google 接口模式</label>
                    <select id="global-google-mode">
                        <option value="native" ${googleMode !== 'openai' ? 'selected' : ''}>原生 Gemini API（推荐：Gemini 4 thinking / thoughtSignature / 长输出）</option>
                        <option value="openai" ${googleMode === 'openai' ? 'selected' : ''}>OpenAI 兼容端点（旧接入方式）</option>
                    </select>
                    <small>文档：<a href="https://aistudio.google.com/docs" target="_blank" rel="noopener">aistudio.google.com/docs</a></small>
                </div>
                <div class="form-group">
                    <label>模型</label>
                    <input type="text" id="global-model-input" list="global-model-list"
                           value="${this.escapeAttr(this.configManager.get('model') || '')}"
                           placeholder="${this.escapeAttr(current?.default_model ? '如 ' + current.default_model : 'qwen-max / gemini-4-argon')}">
                    ${this._modelDatalist('global-model-list', current?.models || [])}
                    <small>可从下拉建议中选择，也可手填自定义模型名。</small>
                </div>
                <div class="form-group">
                    <label>Max Tokens</label>
                    <input type="number" id="global-max-tokens-input" min="256" step="256"
                           value="${Number(this.configManager.get('max_tokens')) || 65536}">
                </div>
                <div class="form-group">
                    <label>Temperature: <span id="global-temp-value">${temperature}</span></label>
                    <input type="range" id="global-temperature-input" min="0" max="2" step="0.1"
                           value="${temperature}">
                    <small>Gemini 4 / 3.6+ 会忽略 temperature；thinking 档位才是主要控制。</small>
                </div>
                <div class="form-group">
                    <label>思考深度</label>
                    <select id="global-thinking-level">
                        <option value="low" ${this.configManager.get('thinking_level') === 'low' ? 'selected' : ''}>低 - 快速响应</option>
                        <option value="medium" ${this.configManager.get('thinking_level') === 'medium' ? 'selected' : ''}>中 - 平衡</option>
                        <option value="high" ${(!this.configManager.get('thinking_level') || this.configManager.get('thinking_level') === 'high') ? 'selected' : ''}>高 - 深度思考</option>
                    </select>
                </div>
                <div class="form-group">
                    <label>记忆轮数</label>
                    <input type="number" id="global-memory-rounds" min="1" max="500"
                           value="${Number(this.configManager.get('memory_rounds')) || 50}">
                    <small>保留最近 N 轮对话作为上下文；更早内容可通过「记忆概括」注入。</small>
                </div>
                <div class="form-group">
                    <label>
                        <input type="checkbox" id="global-tools-enabled" ${this.configManager.get('tools_enabled') !== false ? 'checked' : ''}>
                        启用工具调用（关闭后 AI 只能聊天）
                    </label>
                </div>
                <div class="form-group">
                    <label>Agent模式</label>
                    <select id="global-agent-mode">
                        <option value="code" ${this.configManager.get('agent_mode') === 'code' ? 'selected' : ''}>代码模式</option>
                        <option value="article" ${this.configManager.get('agent_mode') === 'article' ? 'selected' : ''}>文章模式</option>
                        <option value="rp" ${this.configManager.get('agent_mode') === 'rp' ? 'selected' : ''}>RP模式</option>
                    </select>
                </div>
                <button class="glass-btn" id="global-save-btn">保存全局设置</button>
            </div>
        `;
    },

    bindGlobalSettingsEvents() {
        const platformSelect = document.getElementById('global-platform-select');
        const modelInput = document.getElementById('global-model-input');
        const modelList = document.getElementById('global-model-list');
        const googleGroup = document.getElementById('google-mode-group');

        const refreshPlatformUi = () => {
            const p = platformSelect?.value;
            document.querySelectorAll('.api-key-group').forEach(group => {
                const isCurrent = group.dataset.platform === p;
                group.style.opacity = isCurrent ? '1' : '0.6';
                const label = group.querySelector('label');
                if (label) {
                    const bare = label.textContent.replace('（当前）', '').trim();
                    label.textContent = bare + (isCurrent ? '（当前）' : '');
                }
            });
            if (googleGroup) googleGroup.style.display = p === 'Google' ? '' : 'none';

            const platform = this.configManager.getPlatform(p);
            if (modelList && platform) {
                modelList.innerHTML = (platform.models || [])
                    .map(m => `<option value="${this.escapeAttr(m)}"></option>`).join('');
            }
            // 切换平台时只纠正“明显属于其它平台”的模型，不能覆盖本平台的自定义模型。
            // 例如阿里平台下的 qwen4-max 虽然不在建议列表里，但包含 qwen 关键词，
            // 必须保留；否则用户永远存不进自定义模型。
            if (platform && modelInput) {
                const cur = modelInput.value.trim().toLowerCase();
                const fallbackKeywords = {
                    '阿里': ['qwen', '通义'],
                    'DeepSeek': ['deepseek'],
                    '智谱': ['glm', 'chatglm'],
                    'Kimi': ['moonshot', 'kimi'],
                    'Google': ['gemini', 'gemma'],
                };
                const keywordsOf = (p) => (
                    Array.isArray(p.keywords) && p.keywords.length
                        ? p.keywords : (fallbackKeywords[p.id] || [])
                ).map(k => String(k).toLowerCase());

                const ownKeywords = keywordsOf(platform);
                const otherKeywords = this._platforms()
                    .filter(p => p.id !== platform.id)
                    .flatMap(keywordsOf);

                const matchesOwn = ownKeywords.some(k => k && cur.includes(k));
                const matchesOther = otherKeywords.some(k => k && cur.includes(k));

                if (!cur || (matchesOther && !matchesOwn)) {
                    modelInput.value = platform.default_model || '';
                }
            }
        };

        if (platformSelect) platformSelect.addEventListener('change', refreshPlatformUi);
        refreshPlatformUi();

        const tempInput = document.getElementById('global-temperature-input');
        const tempValue = document.getElementById('global-temp-value');
        if (tempInput && tempValue) {
            tempInput.addEventListener('input', () => { tempValue.textContent = tempInput.value; });
        }

        const saveBtn = document.getElementById('global-save-btn');
        if (saveBtn) {
            saveBtn.addEventListener('click', async () => {
                const platform = platformSelect.value;
                document.querySelectorAll('.api-key-input').forEach(input => {
                    this.configManager.setApiKey(input.dataset.platform, input.value.trim());
                });
                const platformCfg = this.configManager.getPlatform(platform);
                let model = modelInput.value.trim();
                if (!model) model = platformCfg?.default_model || '';

                Object.assign(this.configManager.config, {
                    platform,
                    model,
                    max_tokens: parseInt(document.getElementById('global-max-tokens-input').value, 10) || 65536,
                    temperature: parseFloat(document.getElementById('global-temperature-input').value),
                    thinking_level: document.getElementById('global-thinking-level').value,
                    memory_rounds: parseInt(document.getElementById('global-memory-rounds').value, 10) || 50,
                    tools_enabled: document.getElementById('global-tools-enabled').checked,
                    agent_mode: document.getElementById('global-agent-mode').value,
                    google_api_mode: document.getElementById('global-google-mode')?.value || 'native',
                });

                saveBtn.disabled = true;
                saveBtn.textContent = '保存中...';
                try {
                    await this.configManager.saveConfig();
                    saveBtn.textContent = '已保存 ✓';
                } catch (e) {
                    saveBtn.textContent = '保存失败';
                    alert('保存失败：' + e.message);
                } finally {
                    saveBtn.disabled = false;
                    setTimeout(() => saveBtn.textContent = '保存全局设置', 2000);
                }
            });
        }
    },

    // ═══════════════════════════════════════════
    // 对话设置（支持独立绑定模型）
    // ═══════════════════════════════════════════

    renderChatSettings() {
        const hasChat = !!window.app?.chatManager?.currentChatId;
        const platforms = this._platforms();
        const curPlatform = this.configManager.get('platform') || platforms[0]?.id;
        const curPlatformCfg = platforms.find(p => p.id === curPlatform) || platforms[0];
        const tempRaw = Number(this.configManager.get('temperature'));
        const chatTemperature = Number.isFinite(tempRaw) ? tempRaw : 0.7;

        return `
            <div class="settings-form">
                <div class="form-group">
                    <label>记忆轮数</label>
                    <input type="number" id="chat-memory-rounds-input" min="1" max="500"
                           value="${Number(this.configManager.get('memory_rounds')) || 50}">
                    <small>保留最近N轮对话作为上下文</small>
                </div>
                <div class="form-group">
                    <label>
                        <input type="checkbox" id="chat-tools-enabled" ${this.configManager.get('tools_enabled') !== false ? 'checked' : ''}>
                        启用工具调用
                    </label>
                </div>
                <div class="form-group">
                    <label>自定义系统提示词</label>
                    <textarea id="chat-system-prompt-input" rows="4" placeholder="为该对话设置自定义指令（会追加到基础提示词之后，可留空）"></textarea>
                    <small>此设置绑定到当前对话，仅对该对话生效</small>
                </div>
                <hr style="border: none; border-top: 1px solid rgba(0,0,0,0.1); margin: 8px 0;">
                <div class="form-group">
                    <label>
                        <input type="checkbox" id="chat-per-config-enabled">
                        为此对话绑定独立模型
                    </label>
                    <small>开启后此对话使用独立的平台/模型配置，保存在对话记录中</small>
                </div>
                <div id="chat-per-config-section" style="display: none;">
                    <div class="form-group">
                        <label>平台</label>
                        <select id="chat-platform-select">
                            ${platforms.map(p => `<option value="${this.escapeAttr(p.id)}" ${p.id === curPlatform ? 'selected' : ''}>${this.escapeHtml(p.label)}</option>`).join('')}
                        </select>
                    </div>
                    <div class="form-group">
                        <label>模型</label>
                        <input type="text" id="chat-model-input" list="chat-model-list"
                               value="${this.escapeAttr(this.configManager.get('model') || '')}"
                               placeholder="${this.escapeAttr(curPlatformCfg?.default_model || '')}">
                        ${this._modelDatalist('chat-model-list', curPlatformCfg?.models || [])}
                    </div>
                    <div class="form-group">
                        <label>Max Tokens</label>
                        <input type="number" id="chat-max-tokens-input" value="${Number(this.configManager.get('max_tokens')) || 65536}">
                    </div>
                    <div class="form-group">
                        <label>Temperature: <span id="chat-temp-value">${chatTemperature}</span></label>
                        <input type="range" id="chat-temperature-input" min="0" max="2" step="0.1"
                               value="${chatTemperature}">
                    </div>
                    <div class="form-group">
                        <label>思考深度</label>
                        <select id="chat-thinking-level">
                            <option value="low">低 - 快速响应</option>
                            <option value="medium">中 - 平衡</option>
                            <option value="high" selected>高 - 深度思考</option>
                        </select>
                    </div>
                    <div class="form-group">
                        <label>Agent模式</label>
                        <select id="chat-agent-mode">
                            <option value="code">代码模式</option>
                            <option value="article">文章模式</option>
                            <option value="rp">RP模式</option>
                        </select>
                    </div>
                </div>
                <button class="glass-btn" id="chat-save-btn" ${!hasChat ? 'disabled' : ''}>保存对话设置</button>
                ${!hasChat ? '<small>请先新建对话</small>' : ''}
            </div>
        `;
    },

    async bindChatSettingsEvents() {
        const chatId = window.app?.chatManager?.currentChatId;
        const perConfigCheckbox = document.getElementById('chat-per-config-enabled');
        const perConfigSection = document.getElementById('chat-per-config-section');
        const platformSelect = document.getElementById('chat-platform-select');
        const modelInput = document.getElementById('chat-model-input');
        const modelList = document.getElementById('chat-model-list');

        const refreshChatPlatformUi = () => {
            const platform = this.configManager.getPlatform(platformSelect?.value);
            if (modelList && platform) {
                modelList.innerHTML = (platform.models || [])
                    .map(m => `<option value="${this.escapeAttr(m)}"></option>`).join('');
            }
        };
        if (platformSelect) platformSelect.addEventListener('change', refreshChatPlatformUi);

        if (chatId) {
            try {
                const chatConfig = await this.configManager.loadChatConfig(chatId);
                const modelKeys = ['platform', 'model', 'max_tokens', 'temperature',
                    'thinking_level', 'agent_mode'];
                const hasModelBinding = modelKeys.some(k => chatConfig && chatConfig[k] != null);

                if (hasModelBinding) {
                    perConfigCheckbox.checked = true;
                    perConfigSection.style.display = 'block';

                    if (chatConfig.platform) platformSelect.value = chatConfig.platform;
                    if (chatConfig.model) modelInput.value = chatConfig.model;
                    if (chatConfig.max_tokens) document.getElementById('chat-max-tokens-input').value = chatConfig.max_tokens;
                    if (chatConfig.temperature != null) {
                        document.getElementById('chat-temperature-input').value = chatConfig.temperature;
                        document.getElementById('chat-temp-value').textContent = chatConfig.temperature;
                    }
                    if (chatConfig.thinking_level) document.getElementById('chat-thinking-level').value = chatConfig.thinking_level;
                    if (chatConfig.agent_mode) document.getElementById('chat-agent-mode').value = chatConfig.agent_mode;
                    refreshChatPlatformUi();
                }

                // 系统提示词独立于“独立模型”开关，始终回填
                if (chatConfig && chatConfig.system_prompt) {
                    document.getElementById('chat-system-prompt-input').value = chatConfig.system_prompt;
                }
            } catch (e) {
                console.error('加载对话配置失败:', e);
            }
        }

        if (perConfigCheckbox) {
            perConfigCheckbox.addEventListener('change', () => {
                perConfigSection.style.display = perConfigCheckbox.checked ? 'block' : 'none';
                if (perConfigCheckbox.checked) refreshChatPlatformUi();
            });
        }

        const tempInput = document.getElementById('chat-temperature-input');
        const tempValue = document.getElementById('chat-temp-value');
        if (tempInput && tempValue) {
            tempInput.addEventListener('input', () => { tempValue.textContent = tempInput.value; });
        }

        const saveBtn = document.getElementById('chat-save-btn');
        if (saveBtn && chatId) {
            saveBtn.addEventListener('click', async () => {
                this.configManager.set('memory_rounds', parseInt(document.getElementById('chat-memory-rounds-input').value, 10) || 50, true);
                this.configManager.set('tools_enabled', document.getElementById('chat-tools-enabled').checked, true);

                let existing = {};
                try {
                    existing = await this.configManager.loadChatConfig(chatId) || {};
                } catch (e) { existing = {}; }

                const systemPrompt = document.getElementById('chat-system-prompt-input').value.trim();

                if (perConfigCheckbox.checked) {
                    existing.platform = platformSelect.value;
                    existing.model = modelInput.value.trim() || this.configManager.getPlatform(platformSelect.value)?.default_model || '';
                    existing.max_tokens = parseInt(document.getElementById('chat-max-tokens-input').value, 10) || 65536;
                    existing.temperature = parseFloat(document.getElementById('chat-temperature-input').value);
                    existing.thinking_level = document.getElementById('chat-thinking-level').value;
                    existing.agent_mode = document.getElementById('chat-agent-mode').value;
                } else {
                    // 关闭独立模型时删除覆盖，否则后端仍会应用旧配置
                    ['platform', 'model', 'max_tokens', 'temperature', 'thinking_level', 'agent_mode']
                        .forEach(k => delete existing[k]);
                }

                if (systemPrompt) existing.system_prompt = systemPrompt;
                else delete existing.system_prompt;

                saveBtn.disabled = true;
                try {
                    await this.configManager.saveChatConfig(chatId, existing);
                    await this.configManager.saveConfig();
                    saveBtn.textContent = '已保存 ✓';
                    if (window.app?.chatManager?.currentChatId === chatId) {
                        window.app.loadMemory(chatId);
                    }
                } catch (e) {
                    alert('保存对话设置失败：' + e.message);
                } finally {
                    saveBtn.disabled = false;
                    setTimeout(() => saveBtn.textContent = '保存对话设置', 2000);
                }
            });
        }
    },

    // ═══════════════════════════════════════════
    // 联网搜索/网页分析设置
    // ═══════════════════════════════════════════

    renderWebSearchSettings() {
        return `
            <div class="settings-form">
                <div class="form-group">
                    <label>最大结果数</label>
                    <input type="number" id="max-results-input" value="10">
                </div>
                <div class="form-group">
                    <label>搜索语言偏好</label>
                    <select id="search-lang-select">
                        <option value="zh">中文优先</option>
                        <option value="en">英文优先</option>
                        <option value="auto">自动检测</option>
                    </select>
                </div>
            </div>
        `;
    },

    bindWebBrowseEvents() {
        const detectBtn = document.getElementById('browser-detect-btn');
        if (detectBtn) {
            detectBtn.addEventListener('click', () => this.detectBrowser());
        }
    },

    async detectBrowser() {
        const browserSelect = document.getElementById('browser-select');
        const resultDiv = document.getElementById('browser-detect-result');
        const detectBtn = document.getElementById('browser-detect-btn');
        const browser = browserSelect ? browserSelect.value : 'edge';
        if (!resultDiv || !detectBtn) return;

        detectBtn.disabled = true;
        detectBtn.textContent = '⏳ 检测中...';
        resultDiv.style.display = 'none';

        try {
            const response = await fetch(`/api/browser/detect?browser=${encodeURIComponent(browser)}`);
            if (!response.ok) throw new Error('检测失败');
            const data = await response.json();

            const browserNames = { edge: 'Microsoft Edge', chrome: 'Google Chrome', firefox: 'Mozilla Firefox' };
            const driverNames = { edge: 'msedgedriver.exe', chrome: 'chromedriver.exe', firefox: 'geckodriver.exe' };
            const bName = browserNames[browser] || browser;
            const dName = driverNames[browser] || 'WebDriver';

            let html = '';
            html += `<div style="margin-bottom:10px;">`;
            if (data.installed) {
                html += `<div style="color:#2a2;">✅ <b>${this.escapeHtml(bName)}</b> 已安装</div>`;
                html += `<div>版本: ${this.escapeHtml(String(data.version || ''))}</div>`;
                if (data.path && data.path !== bName) html += `<div style="font-size:12px;opacity:0.7;">路径: ${this.escapeHtml(data.path)}</div>`;
            } else {
                html += `<div style="color:#e55;">❌ <b>${this.escapeHtml(bName)}</b> 未检测到</div>`;
                if (data.install_url) {
                    html += `<div><a href="${this.escapeAttr(data.install_url)}" target="_blank" rel="noopener" style="color:rgba(100,150,255,0.9);">📥 下载 ${this.escapeHtml(bName)}</a></div>`;
                }
            }
            html += `</div>`;

            html += `<div style="margin-bottom:10px; padding-top:8px; border-top:1px solid rgba(0,0,0,0.08);">`;
            html += `<div style="font-weight:600; margin-bottom:4px;">WebDriver: ${this.escapeHtml(dName)}</div>`;
            if (data.webdriver_installed) {
                html += `<div style="color:#2a2;">✅ WebDriver 已安装${data.webdriver_version ? ` (版本: ${this.escapeHtml(String(data.webdriver_version))})` : ''}</div>`;
            } else if (data.webdriver_version) {
                html += `<div style="color:#c80;">⚠️ 版本不匹配: 检测到 ${this.escapeHtml(String(data.webdriver_version))}，浏览器需要 ${this.escapeHtml(String(data.version || ''))}</div>`;
                html += `<div style="font-size:12px; opacity:0.7; margin-top:4px;">请下载与浏览器版本匹配的 WebDriver 替换现有文件</div>`;
            } else {
                html += `<div style="color:#c80;">⚠️ WebDriver 未检测到</div>`;
                html += `<div style="font-size:12px; opacity:0.7; margin-top:4px;">将 ${this.escapeHtml(dName)} 放入项目目录或添加到系统 PATH</div>`;
            }
            html += `</div>`;

            if (data.webdriver_download_url || data.webdriver_official_url) {
                html += `<div style="padding-top:8px; border-top:1px solid rgba(0,0,0,0.08);">`;
                html += `<div style="font-weight:600; margin-bottom:4px;">WebDriver 下载:</div>`;
                if (data.webdriver_download_url) {
                    html += `<div><a href="${this.escapeAttr(data.webdriver_download_url)}" target="_blank" rel="noopener" style="color:rgba(100,150,255,0.9); word-break:break-all;">📥 下载匹配版本</a></div>`;
                }
                if (data.webdriver_official_url) {
                    html += `<div style="margin-top:4px;"><a href="${this.escapeAttr(data.webdriver_official_url)}" target="_blank" rel="noopener" style="color:rgba(100,150,255,0.9);">🔗 官方下载页面</a></div>`;
                }
                html += `</div>`;
            }

            html += `<div style="margin-top:10px; padding:8px; background:rgba(100,150,255,0.06); border-radius:6px; font-size:12px; color:inherit; opacity:0.75;">`;
            html += `<b>使用方法:</b><br>`;
            html += `1. 下载与浏览器版本匹配的 WebDriver<br>`;
            html += `2. 解压后将 ${this.escapeHtml(dName)} 放入项目根目录或系统 PATH<br>`;
            html += `3. 网页分析工具将自动使用 Selenium 模式`;
            html += `</div>`;

            resultDiv.innerHTML = html;
            resultDiv.style.display = 'block';
        } catch (error) {
            resultDiv.innerHTML = `<div style="color:#e55;">检测出错: ${this.escapeHtml(error.message)}</div>`;
            resultDiv.style.display = 'block';
        } finally {
            detectBtn.disabled = false;
            detectBtn.textContent = '🔍 检测浏览器环境';
        }
    },

    renderWebBrowseSettings() {
        return `
            <div class="settings-form">
                <div class="form-group">
                    <label>最大内容长度</label>
                    <input type="number" id="max-length-input" value="8000">
                </div>
                <div class="form-group">
                    <label>浏览超时(秒)</label>
                    <input type="number" id="browse-timeout-input" value="30">
                </div>
                <div class="form-group" style="margin-top: 16px;">
                    <label style="font-size: 14px; font-weight: 600;">🌐 浏览器环境检测</label>
                </div>
                <div class="form-group">
                    <label>选择浏览器</label>
                    <select id="browser-select">
                        <option value="edge" selected>Microsoft Edge (默认)</option>
                        <option value="chrome">Google Chrome</option>
                        <option value="firefox">Mozilla Firefox</option>
                    </select>
                </div>
                <div class="form-group">
                    <button id="browser-detect-btn" style="width:100%; padding:8px 16px; border:1px solid rgba(100,150,255,0.4); border-radius:8px; background:rgba(100,150,255,0.1); color:inherit; cursor:pointer; font-size:13px;">
                        🔍 检测浏览器环境
                    </button>
                </div>
                <div id="browser-detect-result" style="display:none; padding:12px; border-radius:8px; background:rgba(0,0,0,0.03); font-size:13px; line-height:1.8;"></div>
            </div>
        `;
    }
};
