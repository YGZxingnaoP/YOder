/**
 * YOderApp - 壁纸功能模块（mixins）
 * 通过 Object.assign 挂载到 YOderApp.prototype
 */
export const wallpaperMixin = {
    showWallpaperModal() {
        document.getElementById('wallpaper-modal').style.display = 'flex';
        
        // 当自定义壁纸激活时显示参数滑块
        const isCustom = document.getElementById('app').classList.contains('custom-wallpaper');
        const paramsDiv = document.getElementById('wallpaper-custom-params');
        if (paramsDiv) {
            paramsDiv.style.display = isCustom ? 'block' : 'none';
        }
        
        // 加载壁纸历史
        this.loadWallpaperHistory();
        
        // 同步滑块到当前值（从缓存读取）
        const blurSlider = document.getElementById('wallpaper-blur-slider');
        const opacitySlider = document.getElementById('wallpaper-opacity-slider');
        if (blurSlider) {
            const savedBlur = this._wpStatus.blur || '8';
            blurSlider.value = savedBlur;
            document.getElementById('blur-value-display').textContent = `${savedBlur}px`;
        }
        if (opacitySlider) {
            const savedOpacity = this._wpStatus.opacity || '35';
            opacitySlider.value = savedOpacity;
            document.getElementById('opacity-value-display').textContent = `${savedOpacity}%`;
        }
    },
    
    /**
     * 加载已保存的壁纸历史列表
     */
    async loadWallpaperHistory() {
        const section = document.getElementById('wallpaper-history-section');
        const list = document.getElementById('wallpaper-history-list');
        if (!section || !list) return;
        
        try {
            const response = await fetch('/api/wallpapers');
            if (!response.ok) return;
            const wallpapers = await response.json();
            
            if (wallpapers.length === 0) {
                section.style.display = 'none';
                return;
            }
            
            section.style.display = 'block';
            const currentFile = this._wpStatus.file || '';
            
            list.innerHTML = wallpapers.map(wp => {
                const isActive = currentFile === wp.filename;
                return `
                    <div class="wallpaper-history-item ${isActive ? 'active' : ''}" 
                         data-filename="${wp.filename}" data-url="${wp.url}"
                         style="aspect-ratio:16/9; border-radius:6px; cursor:pointer; overflow:hidden;
                                border:2px solid ${isActive ? 'rgba(100,150,255,0.8)' : 'rgba(0,0,0,0.1)'};
                                background:url(${wp.url}) center/cover no-repeat;
                                transition:border-color 0.2s;">
                    </div>
                `;
            }).join('');
            
            // 绑定点击事件
            list.querySelectorAll('.wallpaper-history-item').forEach(item => {
                item.addEventListener('click', () => {
                    this.selectSavedWallpaper(item.dataset.url, item.dataset.filename);
                });
            });
        } catch (error) {
            console.error('加载壁纸历史失败:', error);
        }
    },
    
    /**
     * 选择已保存的壁纸
     */
    selectSavedWallpaper(url, filename) {
        let customBg = document.getElementById('custom-bg');
        if (!customBg) {
            customBg = document.createElement('div');
            customBg.id = 'custom-bg';
            document.body.insertBefore(customBg, document.body.firstChild);
        }
        customBg.style.backgroundImage = `url(${url})`;
        customBg.style.display = 'block';
        this.webgl.pause();
        document.body.style.background = 'transparent';
        document.body.classList.remove('webgl-fallback');
        const app = document.getElementById('app');
        app.classList.remove('dark-theme');
        app.classList.add('custom-wallpaper');
        
        this.restoreWallpaperParams();
        
        // 检测壁纸明暗度并自动适配主题
        this.detectWallpaperBrightness(url);
        
        document.querySelectorAll('.wallpaper-option').forEach(opt => {
            opt.classList.toggle('active', opt.dataset.wallpaper === 'custom');
        });
        
        this._wpStatus.type = 'custom';
        this._wpStatus.url = url;
        this._wpStatus.file = filename;
        delete this._wpStatus.data;
        this._saveWallpaperStatus();
        
        // 更新历史列表选中状态
        document.querySelectorAll('.wallpaper-history-item').forEach(item => {
            item.style.borderColor = item.dataset.filename === filename ? 'rgba(100,150,255,0.8)' : 'rgba(0,0,0,0.1)';
        });
        
        const paramsDiv = document.getElementById('wallpaper-custom-params');
        if (paramsDiv) paramsDiv.style.display = 'block';
        document.getElementById('wallpaper-modal').style.display = 'none';
    },
    
    setWallpaper(type) {
        this.wallpaperType = type;
        const customBg = document.getElementById('custom-bg');
        const app = document.getElementById('app');
        
        // 移除WebGL后备渐变
        document.body.classList.remove('webgl-fallback');
        
        // 更新选中状态
        document.querySelectorAll('.wallpaper-option').forEach(opt => {
            opt.classList.toggle('active', opt.dataset.wallpaper === type);
        });
        
        switch (type) {
            case 'webgl':
                this.webgl.resume();
                if (customBg) customBg.style.display = 'none';
                document.body.style.background = '#f0f0f5';
                app.classList.remove('dark-theme', 'custom-wallpaper', 'wp-light', 'wp-dark');
                break;
            case 'dark':
                this.webgl.pause();
                if (customBg) customBg.style.display = 'none';
                document.body.style.background = '#1a1a2e';
                app.classList.add('dark-theme');
                app.classList.remove('custom-wallpaper', 'wp-light', 'wp-dark');
                break;
            case 'custom':
                // 由 setCustomWallpaper 处理
                return;
        }
        
        // 保存偏好
        this._wpStatus.type = type;
        delete this._wpStatus.url;
        delete this._wpStatus.file;
        delete this._wpStatus.data;
        this._saveWallpaperStatus();
        
        // 关闭模态框
        document.getElementById('wallpaper-modal').style.display = 'none';
    },
    
    setCustomWallpaper(file) {
        const reader = new FileReader();
        reader.onload = async (e) => {
            const dataUrl = e.target.result;
            let customBg = document.getElementById('custom-bg');
            if (!customBg) {
                customBg = document.createElement('div');
                customBg.id = 'custom-bg';
                document.body.insertBefore(customBg, document.body.firstChild);
            }
            customBg.style.backgroundImage = `url(${dataUrl})`;
            customBg.style.display = 'block';
            this.webgl.pause();
            document.body.style.background = 'transparent';
            document.body.classList.remove('webgl-fallback');
            const app = document.getElementById('app');
            app.classList.remove('dark-theme');
            app.classList.add('custom-wallpaper');
            
            // 应用已保存的壁纸参数
            this.restoreWallpaperParams();
            
            // 检测壁纸明暗度并自动适配主题
            this.detectWallpaperBrightness(dataUrl);
            
            // 更新选中状态
            document.querySelectorAll('.wallpaper-option').forEach(opt => {
                opt.classList.toggle('active', opt.dataset.wallpaper === 'custom');
            });
            
            this._wpStatus.type = 'custom';
            
            // 上传壁纸到后端备份
            try {
                const formData = new FormData();
                formData.append('file', file);
                const uploadRes = await fetch('/api/wallpapers/upload', { method: 'POST', body: formData });
                if (uploadRes.ok) {
                    const uploadData = await uploadRes.json();
                    this._wpStatus.url = uploadData.url;
                    this._wpStatus.file = uploadData.filename;
                    delete this._wpStatus.data;
                } else {
                    // 上传失败，回退到存储 dataURL
                    this._wpStatus.data = dataUrl;
                }
            } catch (err) {
                this._wpStatus.data = dataUrl;
            }
            this._saveWallpaperStatus();
            
            // 刷新壁纸历史列表
            this.loadWallpaperHistory();
            
            // 显示参数滑块并关闭模态框
            const paramsDiv = document.getElementById('wallpaper-custom-params');
            if (paramsDiv) paramsDiv.style.display = 'block';
            document.getElementById('wallpaper-modal').style.display = 'none';
        };
        reader.readAsDataURL(file);
    },
    
    /**
     * 检测壁纸明暗度，自动切换 wp-light / wp-dark 类
     * 通过canvas采样计算平均亮度，阈值 128
     */
    async detectWallpaperBrightness(src) {
        return new Promise((resolve) => {
            const img = new Image();
            img.crossOrigin = 'anonymous';
            img.onload = () => {
                const canvas = document.createElement('canvas');
                const ctx = canvas.getContext('2d');
                // 缩小到 50x50 采样，足够计算平均亮度
                canvas.width = 50;
                canvas.height = 50;
                ctx.drawImage(img, 0, 0, 50, 50);
                const data = ctx.getImageData(0, 0, 50, 50).data;
                let totalBrightness = 0;
                const pixelCount = data.length / 4;
                for (let i = 0; i < data.length; i += 4) {
                    // 感知亮度公式：0.299R + 0.587G + 0.114B
                    totalBrightness += 0.299 * data[i] + 0.587 * data[i + 1] + 0.114 * data[i + 2];
                }
                const avgBrightness = totalBrightness / pixelCount;
                const app = document.getElementById('app');
                if (avgBrightness > 140) {
                    // 亮色壁纸 → 白底黑字
                    app.classList.add('wp-light');
                    app.classList.remove('wp-dark');
                } else {
                    // 暗色壁纸 → 黑底白字
                    app.classList.add('wp-dark');
                    app.classList.remove('wp-light');
                }
                // 持久化结果
                this._wpStatus.brightness = avgBrightness > 140 ? 'light' : 'dark';
                this._saveWallpaperStatus();
                console.log(`壁纸亮度: ${avgBrightness.toFixed(1)} → ${avgBrightness > 140 ? '亮色' : '暗色'}`);
                resolve(avgBrightness);
            };
            img.onerror = () => {
                // 加载失败默认暗色
                const app = document.getElementById('app');
                app.classList.add('wp-dark');
                app.classList.remove('wp-light');
                resolve(80);
            };
            img.src = src;
        });
    },
    
    /**
     * 应用壁纸明暗类（从 localStorage 恢复，避免重复计算）
     */
    applyWallpaperTheme() {
        const brightness = this._wpStatus.brightness || 'dark';
        const app = document.getElementById('app');
        if (brightness === 'light') {
            app.classList.add('wp-light');
            app.classList.remove('wp-dark');
        } else {
            app.classList.add('wp-dark');
            app.classList.remove('wp-light');
        }
    },
    
    /**
     * 启动时恢复壁纸设置
     */
    async restoreWallpaper() {
        // 从 status.json 加载壁纸状态
        try {
            const res = await fetch('/api/wallpapers/status');
            if (res.ok) {
                this._wpStatus = await res.json();
            }
        } catch (e) {
            console.warn('加载壁纸状态失败:', e);
        }
        
        const type = this._wpStatus.type;
        if (!type) return;
        
        if (type === 'custom') {
            // 优先使用URL（服务端文件），回退到 dataURL
            const url = this._wpStatus.url;
            const data = this._wpStatus.data;
            const bgSrc = url || data;
            
            if (bgSrc) {
                let customBg = document.getElementById('custom-bg');
                if (!customBg) {
                    customBg = document.createElement('div');
                    customBg.id = 'custom-bg';
                    document.body.insertBefore(customBg, document.body.firstChild);
                }
                customBg.style.backgroundImage = `url(${bgSrc})`;
                customBg.style.display = 'block';
                this.webgl.pause();
                document.body.style.background = 'transparent';
                document.getElementById('app').classList.add('custom-wallpaper');
                
                // 恢复壁纸参数（模糊度、透明度）
                this.restoreWallpaperParams();
                
                // 应用已保存的主题检测结果
                this.applyWallpaperTheme();
                
                // 异步重新检测亮度（确保最新）
                this.detectWallpaperBrightness(bgSrc);
            }
        } else {
            this.setWallpaper(type);
        }
    },
    
    /**
     * 恢复已保存的壁纸参数（模糊度、透明度）
     */
    restoreWallpaperParams() {
        const blur = this._wpStatus.blur || '8';
        document.documentElement.style.setProperty('--wp-blur', `${blur}px`);
        
        const opacity = this._wpStatus.opacity || '35';
        this.applyWallpaperOpacity(opacity);
    },
    
    /**
     * 将壁纸状态保存到 wallpapers/status.json
     */
    _saveWallpaperStatus() {
        fetch('/api/wallpapers/status', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(this._wpStatus)
        }).catch(e => console.warn('保存壁纸状态失败:', e));
    },
    
    /**
     * 应用面板透明度（通过inline style覆盖CSS）
     */
    applyWallpaperOpacity(percent) {
        const alpha = (percent / 100).toFixed(2);
        const bgColor = `rgba(0, 0, 0, ${alpha})`;
        const app = document.getElementById('app');
        if (!app.classList.contains('custom-wallpaper')) return;
        
        // 更新所有面板的背景色
        app.querySelectorAll('.sidebar, #chat-main, #input-area, .todolist-panel').forEach(el => {
            el.style.background = bgColor;
        });
    }
};
