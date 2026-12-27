# Medya Günlüğü — Eklenti Geliştirme Rehberi (SDK v2)

Medya Günlüğü **2 katmanlı** bir eklenti mimarisi sunar:

1. **Kozmetik Eklentiler (`type: "cosmetic"`)** — Renk teması, açık/koyu `color_scheme`, özel CSS, duvar kağıdı, yazı tipi, özel **SVG/PNG ikon paketi (`icon_pack`)**, kategori renk/ikonları, ödül şablonları ve arama motoru ön ayarları. **Kod çalıştırmaz** (tamamen güvenli), `.json` veya varlıklarla birlikte `.zip` olarak paylaşılabilir.
2. **Python Özellik Eklentileri (`type: "python"`)** — 10 olay kancası (*hooks*), güvenli CRUD + okuma sağlayan **Python SDK v2 (`PluginContext`)**, özel REST API uç noktaları (`/api/plugins/<id>/custom/...`), eklentiye özel ayarlar ve opsiyonel **`ui.js` Frontend SDK v2** modülü (üst bar butonu, sol menüde özel sayfa, kayıt modalı aksiyonu).

## Klasör Yapısı & Paylaşım
- `plugins/` → Uygulama ile gelen dahili örnek temalar ve eklentiler.
- `data/plugins/` → Kullanıcının oluşturduğu veya `.json` / `.zip` olarak yüklediği eklentiler (güncellemelerde silinmez).
- **Dışa Aktarma:** Ayarlar → Eklentiler'den tek dosyalı temalar **JSON**, `assets/` veya `icon_pack` içeren klasörlü temalar ve Python eklentileri **ZIP** olarak tek tıkla paketlenebilir.
- **Paket Limitleri:** `.zip` içinde en fazla **250 dosya** ve **20 MB** açılmış boyut desteklenir.
- **Sürüm Uyumluluğu:** `plugin.json` içine opsiyonel `"min_app_version": "2.5.0"` eklersen, eski sürüm kullanan kişilere eklenti kartında uyumluluk uyarısı gösterilir.

---

## 1) İkon Standardı (`<i>icon_name</i>` & `icon_pack`)

Medya Günlüğü'nde tüm arayüz ikonları yerel çevrimdışı **Google Material Symbols Outlined** fontu ile `<i>icon_name</i>` biçiminde çalışır (emojiler yerine).
- `plugin.json` içindeki `"icon"` alanına doğrudan Material Symbols adı yazabilirsin (örn. `"palette"`, `"terminal"`, `"history_edu"`, `"sports_esports"` — 48 karaktere kadar desteklenir).
- Bir kozmetik tema, uygulamadaki tüm `<i>` ikonlarını kendi **SVG/PNG/WebP** ikonlarıyla değiştirmek için `"icon_pack"` tanımlayabilir (en fazla **250 ikon**):

```json
{
  "icon_pack": {
    "pixelated": true,
    "icons": {
      "home": "assets/icons/home.svg",
      "stadia_controller": "assets/icons/game.svg",
      "star": "assets/icons/star.svg",
      "settings": "assets/icons/settings.svg"
    }
  }
}
```
> Referans: `plugins/win95-classic/plugin.json` (45 orijinal 16×16 piksel-art SVG ikon eşlemesi).

---

## 2) Kozmetik JSON / Klasörlü Tema Şablonu

```json
{
  "id": "benim-temam",
  "name": "Benim Özel Temam",
  "version": "1.0.0",
  "min_app_version": "2.5.0",
  "author": "Adın",
  "icon": "palette",
  "type": "cosmetic",
  "showcase": false,
  "exclusive_theme": true,
  "description": "Kısa tema açıklaması",
  "css_files": ["style.css"],
  "theme": {
    "color_scheme": "dark",
    "variables": {
      "--bg-base": "#0b1020",
      "--bg-elevated": "#121a30",
      "--bg-card": "#18223d",
      "--bg-input": "#0b1020",
      "--border": "rgba(148, 163, 184, 0.22)",
      "--text-main": "#f8fafc",
      "--text-muted": "#94a3b8",
      "--text-dim": "#64748b",
      "--accent": "#38bdf8",
      "--accent-2": "#a855f7",
      "--radius-sm": "8px",
      "--radius-md": "12px",
      "--radius-lg": "16px"
    },
    "font_family": "'Inter', 'Segoe UI', sans-serif",
    "wallpaper_url": "",
    "wallpaper_opacity": 0.22
  },
  "presets": {
    "award_templates": {
      "ozel_odul": {
        "label": "Özel Ödül Listem",
        "items": [
          { "icon": "military_tech", "title": "Yılın Favorisi" }
        ]
      }
    }
  },
  "custom_css": ""
}
```

### Temalar İçin Kritik CSS İpuçları (v2)
- **Kapsam İzolasyonu:** Aktif tema `body.pl-theme-<id>` ve `html[data-plugin-themes~="<id>"]` sınıflarını/niteliklerini alır. Tüm özel CSS kurallarını bunlarla başlat ki tema kapatıldığında sıfır kalıntı kalsın.
- **Açık / Koyu Ton:** `theme.color_scheme` alanına `"light"` veya `"dark"` ver; tarayıcı/WebView yerel `<select>` ve giriş kontrolleri buna göre uyumlanır (`html[data-plugin-color-scheme="light"]`).
- **Özel Kaydırma Çubuğu (Chromium / Edge / WebView2 Tuzağı):**
  Chromium 121+ motorunda bir elemana standart `scrollbar-color` veya `scrollbar-width` yazmak **tüm `::-webkit-scrollbar` stillerini iptal eder!** Firefox desteğini mutlaka `@supports` ile ayır:
  ```css
  /* Chromium / Edge / WebView2 özel scrollbar */
  html[data-plugin-themes~="benim-temam"]::-webkit-scrollbar,
  body.pl-theme-benim-temam ::-webkit-scrollbar { width: 16px; height: 16px; }

  /* Sadece Firefox yedeği */
  @supports not selector(::-webkit-scrollbar) {
    body.pl-theme-benim-temam, body.pl-theme-benim-temam * {
      scrollbar-width: thin;
      scrollbar-color: #808080 #dfdfdf;
    }
  }
  ```
- **Yeni Duyarlı (Responsive) ve Ölçekleme Değişkenleri:**
  - Yazı tipi ölçeği: `--fs-scale` (`0.88` / `1` / `1.14`) — sabit `px` yerine mevcut ölçekle uyumlu kal.
  - Kenar çubuğu genişliği: `--sidebar-w` ve daraltılmış mod `.sidebar.is-collapsed`.
  - Kullanıcı düzen/yoğunluk nitelikleri: `html[data-density="compact|normal|comfortable"]`, `html[data-layout-mode="auto|compact|wide"]`, `html[data-reduce-motion="1"]`.
- **Önemli Bileşen Sınıfları:**
  - Liste/Tablo görünümü: `.media-table`, `.media-table-wrap`, `.media-table thead th`, `.media-table tbody tr`.
  - Tier List: `.tier-board`, `.tier-row`, `.tier-items-zone`, `.tier-pool`, `.tier-card`.
  - Drama & Skandal: `.drama-stepper`, `.drama-card`, `.drama-flames .flame.lit`.
  - Eklenti açma/kapama anahtarı: `.pl-switch`, `.pl-slider`, `.pl-slider::before` (köşeleri sıfırlarken `*, *::before, *::after` kullan!).
  - Panel küçültme butonu: `.panel-min-btn` ve `.panel.is-minimized`.
- **Hazır Referanslar:** `plugins/win95-classic/`, `plugins/obsidian-sovereign/`, `plugins/pastel-90s-os/`, `plugins/crt-p31-green/`, `plugins/amber-mainframe/`, `plugins/frutiger-aero-2007/`, `plugins/dark-academia-library/`, `plugins/manga-ink-print/`.

---

## 3) Python Özellik Eklentisi (SDK v2)

**`data/plugins/ornek-eklenti/plugin.json`:**
```json
{
  "id": "ornek-eklenti",
  "name": "Örnek Python Eklentisi",
  "version": "2.0.0",
  "min_app_version": "2.5.0",
  "author": "Adın",
  "icon": "code_blocks",
  "type": "python",
  "entry": "main.py",
  "frontend_entry": "ui.js",
  "description": "Kayıtları otomatik etiketler ve özel istatistik sayfası ekler.",
  "config_schema": [
    { "key": "auto_tag", "label": "Otomatik Etiket", "type": "text", "default": "2026" }
  ]
}
```

### `PluginContext` (`ctx`) — Backend SDK v2 Metotları
Doğrudan `sqlite3` açmadan (ve AST güvenlik uyarısı tetiklemeden!) tüm verilere güvenli şekilde erişebilirsin:

| Metot / Özellik | Açıklama |
|---|---|
| `ctx.api_version` / `ctx.app_version` | Eklenti SDK sürümü (`2`) ve uygulama sürümü |
| `ctx.data_dir` | Eklentiye özel kalıcı dosya dizini (`data/plugins/_storage/<id>`) |
| `ctx.log(msg)` | Eklenti kartındaki Günlük paneline satır yazar |
| `ctx.get_config()` / `ctx.set_config(dict)` | Eklenti ayarlarını okur / kaydeder |
| `ctx.get_app_settings()` | Dil, yoğunluk, font ölçeği, düzen modu (gizli anahtarlar hariç) |
| `ctx.list_entries(category=None, status=None)` | Kütüphane kayıtlarını listeler |
| `ctx.get_entry(entry_id)` | Tek bir kaydı getirir |
| `ctx.create_entry(payload)` | Şema doğrulamasıyla yeni kütüphane kaydı oluşturur |
| `ctx.update_entry(entry_id, fields)` | Var olan kaydı kısmen günceller |
| `ctx.list_episodes(entry_id)` | Dizi/anime bölüm kayıtlarını listeler |
| `ctx.list_dramas()` | Drama & Skandal kayıtlarını listeler |
| `ctx.list_calendar_events(year=None)` | Takvimdeki çıkış/hatırlatma etkinliklerini listeler |
| `ctx.add_calendar_event(payload)` | Takvime yeni etkinlik ekler |
| `ctx.register_hook(event_name, fn)` | Olay kancası kaydeder |
| `ctx.register_route(method, subpath, fn)` | `/api/plugins/<id>/custom<subpath>` uç noktası açar |
| `ctx.add_action(id, label, icon="bolt", method="POST", endpoint="/run")` | Eklenti kartına hızlı aksiyon butonu ekler |

### Kullanılabilir Olay Kancaları (*Hooks*)
1. `app_started(info, ctx)` — Uygulama başlatıldığında (`version`, `android`, `mode`)
2. `entry_before_save(payload, is_create, ctx) -> dict` — Kayıt kaydedilmeden önce alanları zenginleştirir/düzenler
3. `entry_created(entry, ctx)` — Yeni kayıt oluşturulduğunda
4. `entry_updated(entry, ctx)` — Kayıt güncellendiğinde
5. `entry_deleted(entry_id, ctx)` — Kayıt silindiğinde
6. `episode_updated(entry_id, info, ctx)` — Bölüm eklendiğinde/puanlandığında/toplu işaretlendiğinde
7. `drama_updated(action, data, ctx)` — Drama veya drama olayı oluşturulduğunda/güncellendiğinde/silindiğinde
8. `calendar_updated(action, data, ctx)` — Takvim etkinliği değiştiğinde
9. `sync_completed(source, stats, ctx)` — MAL, HLTB (`hltb_pull`/`hltb_csv`/`hltb_json`) veya PC↔Android LAN eşitlemesi bittiğinde
10. `search_results(category, query, results, ctx) -> list` — Çevrimiçi arama sonuçlarını zenginleştirir

---

## 4) Frontend UI SDK v2 (`ui.js`)

Python eklentileri isteğe bağlı `ui.js` (ES Module) ile arayüze doğal bileşenler ekleyebilir. Tüm HTML çıktılarında sabit koyu renkler yerine `var(--bg-elevated)`, `var(--border)`, `var(--text-main)`, `var(--text-muted)`, `var(--accent)` değişkenlerini kullan ki tüm temalarda (Win95 dahil) kusursuz görünsün!

```js
export function onLoad(sdk) {
  // 1) Üst bara hızlı buton (Material ikon adı ile — tema icon_pack uyumlu!)
  sdk.registerTopbarButton({
    id: "quick_btn",
    icon: "auto_awesome",
    label: "Özet",
    onClick: async () => {
      const res = await sdk.callRoute("GET", "/summary");
      sdk.showReportModal(res.title, res.report_html);
    },
  });

  // 2) Sol menüye tamamen özel sayfa ekle (otomatik "EKLENTİLER" grubu oluşur)
  sdk.registerNavPage({
    id: "lab",
    label: "İstatistik Lab",
    icon: "science",
    title: "İstatistik Laboratuvarı",
    subtitle: "Özel eklenti analiz görünümü",
    accent: "#22c55e",
    render: async (container) => {
      const entries = sdk.getEntries();
      container.innerHTML = `<div class="panel" style="padding:20px">
        <h3>${sdk.iconHtml("science")} Toplam ${entries.length} kayıt (Dil: ${sdk.esc(sdk.getLanguage())})</h3>
      </div>`;
    },
  });

  // 3) Kayıt Düzenle modalına kategoriye özel aksiyon butonu ekle
  sdk.registerEntryAction({
    id: "inspect_game",
    label: "Hızlı Analiz",
    icon: "bolt",
    categories: ["game", "anime"], // boş/null ise tüm kategorilerde görünür
    onClick: (entry) => {
      sdk.toast(`${entry.title} analiz edildi`, "info");
    },
  });
}

export function onUnload() {
  // SDK, registerTopbarButton / registerNavPage / registerEntryAction öğelerini otomatik temizler.
}
```

### Güvenlik Modeli
- **Kozmetik Temalar:** Asla `.py` veya `.js` içeremez; CSS içindeki harici `url(http...)`, `@import`, `javascript:` ve SVG `<script>` blokları otomatik temizlenir.
- **Python Eklentileri:** Kurulduğunda kapalı başlar; kullanıcı AST risk taraması ve kaynak kod önizlemesi sonrası onay verdiğinde **SHA-256 kod kilidi** ile imzalanır. Diskteki herhangi bir `.py` / `.js` / `plugin.json` dosyası sonradan değişirse eklenti otomatik kilitlenir.
- **Eklenti Koruması (Güvenli Mod):** Tek tıkla tüm Python eklentilerini anında durdurur; sadece JSON kozmetik temalar çalışmaya devam eder.
