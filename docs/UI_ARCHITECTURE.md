# Medya Günlüğü — Dinamik Arayüz & İkon Mimarisi (Sıfır Node.js)

Bu belge, **Issue #15 ("Daha Dinamik bir rewrite")** ve **Google Material Symbols (`<i>icon</i>`)** standardı sonrasında arayüze yeni sayfa, modal, ayar kartı veya bileşen eklerken izlenecek kuralları özetler.

---

## 1. İkon Standardı: Yalnızca `<i>icon_name</i>` (Emoji Yok)

- Uygulama, resmi **Google Material Symbols Outlined** fontunu yerel olarak `static/fonts/MaterialSymbolsOutlined.woff2` dosyasında barındırır (tamamen çevrimdışı çalışır; Windows `.exe` ve Android `.apk` paketlerine otomatik dahil edilir).
- **Kural:** Tüm arayüz ikonları yalnızca `<i>icon_name</i>` biçiminde yazılır:
  ```html
  <button class="btn-primary"><i>save</i> Kaydet</button>
  <i class="ic-sm">tune</i>
  <i class="ic-lg ic-fill">star</i>
  ```
- **Yardımcı Boyut Sınıfları (`base.css`):** `.ic-xs` (14px), `.ic-sm` (16px), `.ic-md` (18px, varsayılan), `.ic-lg` (22px), `.ic-xl` (32px), `.ic-fill` (dolu stil).
- **Yasak / Dikkat:**
  - Eğik metin için `<i>` değil mutlaka `<em>` kullanın (`<i>` global olarak ikon fontuna bağlıdır).
  - `<option>`, `title="..."`, `placeholder="..."`, `toast(...)`, `confirm(...)` ve `<canvas>` (`ctx.fillText`) gibi düz metin alanlarına **`<i>...</i>` veya emoji koymayın** — saf metin kullanın.
  - JS tarafında yeni ikon eklerken `static/js/icons.js` içindeki `icon("save")` veya `iconHtml(val, "star")` fonksiyonlarını kullanın.
  - `static/js/i18n.js` tüm `<i>` düğümlerini çeviriden otomatik hariç tutar; ikon ligatür isimleri İngilizce/Türkçe değişiminde asla bozulmaz.

---

## 2. Python Modüler HTML Şablonları (`backend/template_engine.py`)

`static/index.html` artık 3.200 satırlık tek bir dosya yerine **~53 satırlık ana iskelet**tir. Parçalar `static/templates/` altında yaşar ve `backend/template_engine.py` tarafından `mtime` önbellekli olarak 0 ms maliyetle birleştirilir (geliştirmede dosya kaydı anında yansır, Node.js veya harici `pip` gerekmez).

### Klasör Yapısı
- `static/index.html` — Ana iskelet (`{% include ... %}`)
- `static/templates/partials/` — `sidebar.html`, `topbar.html`
- `static/templates/views/` — Her görünüm ayrı dosya (`dashboard.html`, `library.html`, `calendar.html`, ..., `settings.html`)
- `static/templates/views/settings/` — `nav.html` + 9 ayrı ayar sekmesi (`pane_general.html`, `pane_sync.html`, ...)
- `static/templates/modals/` — Modallar ayrı dosyalarda (`entry.html`, `gif.html`, `update.html`, ...)

### Kullanılabilir Şablon Makroları
```html
<!-- Parça ekleme -->
{% include "views/library.html" %}

<!-- İkon -->
{% icon "save" %}
{% icon "star" class="ic-fill" %}

<!-- Sidebar menü öğesi -->
{% nav_item view="library" cat="game" icon="stadia_controller" label="Oyunlar" accent="#38bdf8" badge_id="badge-game" cls="cat-nav" %}

<!-- Ayarlar sol menü sekmesi -->
{% snav_item pane="general" icon="dashboard" title="Genel & Görünüm" sub="Dil, tema, boyut & kısayollar" active="true" %}

<!-- Standart Modal Kabuğu -->
{% modal id="ornekModal" dialog_cls="modal-md" title="Başlık" title_id="ornekTitle" icon="tune" close_id="btnCloseOrnek" %}
  <div class="modal-body">...</div>
{% endmodal %}

<!-- Standart Ayar Kartı -->
{% settings_card icon="cloud_upload" title="Bulut Yedekleme" desc="Açıklama..." %}
  ...
{% endsettings_card %}
```

---

## 3. Sıfır-Bağımlılık JS UI Bileşen Kiti (`static/js/ui.js`)

Dinamik DOM üretirken elle `esc(...)` ve kopya-yapıştır `<div>` yazmak yerine `static/js/ui.js` bileşenlerini kullanın. Tüm bileşenler **Light DOM** üretir; bu nedenle 11 CSS teması (`body.pl-theme-*`) ve `RecyclerView` ile %100 uyumludur.

```js
import { html, ic, EmptyState, Badge, ActionBtn, CardShell, StatCard } from "./ui.js";

// 1. Otomatik XSS kaçışlı şablon motoru
el.innerHTML = html`
  <div class="my-box">
    <h3>${ic("sync")} ${userTitle}</h3>
  </div>
`.value;

// 2. Standart Boş Durum Ekranı
grid.innerHTML = EmptyState({
  iconName: "inbox",
  title: "Henüz kayıt yok",
  subtitle: "İlk kaydını ekleyerek başla.",
  actionHtml: ActionBtn({ id: "btnAddFirst", iconName: "add", label: "Yeni Ekle", cls: "btn-primary" }),
});
```

---

## 4. Test Sözleşmesi
- `tests/test_app.py` içindeki `test_17` tüm `static/js/*.js` dosyalarının sorguladığı `#id` değerlerinin derlenmiş `index.html` içinde var olduğunu otomatik doğrular.
- `test_38` şablon motorunu, yerel `.woff2` font sunumunu, `<i>` ikon standardını ve sıfır emoji kuralını otomatik test eder.
