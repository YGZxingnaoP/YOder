/**
 * 配置管理器
 */
export class ConfigManager {
    constructor() {
        this.config = null;
        this.toolsConfig = null;
        // 平台能力清单（来自 /api/platforms；失败时用内置回退）
        this.platforms = this._fallbackPlatforms();
        this.defaultGoogleMode = 'native';
    }

    _fallbackPlatforms() {
        return [
            { id: '阿里', label: '阿里通义千问', default_model: 'qwen-max', models: ['qwen4-max', 'qwen-max', 'qwen-plus'], keywords: ['qwen', '通义'], api_style: 'openai' },
            { id: 'DeepSeek', label: 'DeepSeek', default_model: 'deepseek-chat', models: ['deepseek-chat', 'deepseek-reasoner'], keywords: ['deepseek'], api_style: 'openai' },
            { id: '智谱', label: '智谱 GLM', default_model: 'glm-4-plus', models: ['glm-4-plus', 'glm-4-air'], keywords: ['glm', 'chatglm'], api_style: 'openai' },
            { id: 'Kimi', label: 'Kimi（月之暗面）', default_model: 'moonshot-v1-128k', models: ['moonshot-v1-128k'], keywords: ['moonshot', 'kimi'], api_style: 'openai' },
            {
                id: 'Google', label: 'Google Gemini', default_model: 'gemini-4-argon',
                models: ['gemini-4-argon', 'gemini-4-carbon', 'gemini-4-hydrogen', 'gemini-3.8-flash'],
                keywords: ['gemini', 'gemma'],
                api_style: 'gemini', native_gemini: true,
            },
        ];
    }

    async loadConfig() {
        try {
            const [cfgResp, platResp] = await Promise.all([
                fetch('/api/config'),
                fetch('/api/platforms').catch(() => null),
            ]);
            this.config = await cfgResp.json();
            if (!this.config.api_keys) this.config.api_keys = {};
            if (!this.config.google_api_mode) this.config.google_api_mode = 'native';

            if (platResp && platResp.ok) {
                const data = await platResp.json();
                if (Array.isArray(data.platforms) && data.platforms.length) {
                    this.platforms = data.platforms;
                }
                if (data.default_google_mode) this.defaultGoogleMode = data.default_google_mode;
            }
        } catch (error) {
            console.error('加载配置失败:', error);
            this.config = this.getDefaultConfig();
        }
    }

    getPlatform(id) {
        return this.platforms.find(p => p.id === id) || null;
    }

    getDefaultConfig() {
        return {
            platform: '阿里',
            model: 'qwen-max',
            max_tokens: 65536,
            temperature: 0.7,
            thinking_level: 'high',
            memory_rounds: 50,
            legacy_chain: false,
            tools_enabled: true,
            agent_mode: '',
            api_keys: {},
            google_api_mode: 'native',
        };
    }

    async saveConfig() {
        try {
            const resp = await fetch('/api/config', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(this.config)
            });
            if (!resp.ok) {
                const err = await resp.json().catch(() => ({}));
                throw new Error(err.detail || `保存失败 (${resp.status})`);
            }
            return true;
        } catch (error) {
            console.error('保存配置失败:', error);
            throw error;
        }
    }

    /**
     * 获取指定平台的 API Key
     */
    getApiKey(platform) {
        return this.config?.api_keys?.[platform] || '';
    }

    /**
     * 设置指定平台的 API Key
     */
    setApiKey(platform, key) {
        if (!this.config.api_keys) {
            this.config.api_keys = {};
        }
        this.config.api_keys[platform] = key;
    }

    /**
     * 加载对话级配置覆盖
     */
    async loadChatConfig(chatId) {
        try {
            const response = await fetch(`/api/chats/${encodeURIComponent(chatId)}/config`);
            if (!response.ok) return {};
            return await response.json();
        } catch (error) {
            console.error('加载对话配置失败:', error);
            return {};
        }
    }

    /**
     * 保存对话级配置覆盖
     */
    async saveChatConfig(chatId, config) {
        try {
            const resp = await fetch(`/api/chats/${encodeURIComponent(chatId)}/config`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(config)
            });
            if (!resp.ok) throw new Error(`保存失败 (${resp.status})`);
        } catch (error) {
            console.error('保存对话配置失败:', error);
            throw error;
        }
    }

    toggleLegacyChain() {
        this.config.legacy_chain = !this.config.legacy_chain;
        this.saveConfig().catch(() => {});
    }

    get(key) {
        return this.config?.[key];
    }

    set(key, value, silent = false) {
        if (this.config) {
            this.config[key] = value;
            if (!silent) {
                this.saveConfig().catch(() => {});
            }
        }
    }
}
