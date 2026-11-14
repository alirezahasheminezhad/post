# 📦 رهگیر پست (post-tracker)

ربات پیگیری مرسوله‌های پست ایران در **تلگرام** و **روبیکا**. کد رهگیری و اسم صاحب مرسوله را می‌گیرد، هر روز ساعت **۸:۳۰ (تهران)** همه را استعلام می‌کند و هر تغییری را خبر می‌دهد.

## قابلیت‌ها

- ثبت مرسوله با `/add` (گام‌به‌گام یا یک‌خطی: `/add <کد> <اسم> #برچسب`)، تشخیص خودکار کد رهگیری در هر پیام
- لیست در حال پیگیری، تاریخچه تحویل‌شده‌ها، جستجو (اسم/کد/برچسب/وضعیت)، ویرایش اسم، حذف با تأیید
- برچسب (`#مشتری`) برای دسته‌بندی و فیلتر لیست
- گزارش روزانه + دکمه «چک الان» برای هر مرسوله، با نوار پیشرفت زنده
- هشدار گیر کردن (۳ روز در یک شهر)، تأخیر (۱۰ روز از ثبت)، توقف پیگیری پس از ۹۰ روز بدون تحویل
- نمایش نامه‌رسان + عکس او (از post.ir)
- خروجی اکسل کامل (مرسوله‌ها + ریز مراحل)؛ تاریخچه در `history/history.xlsx` هم ذخیره می‌شود

## معماری

```
Telegram webhook ─┐
                  ├─► Cloudflare Worker (worker.mjs) ──► KV (ذخیره مرسوله‌ها/وضعیت‌ها)
Rubika poller ────┘         │ dispatch (workflow_dispatch)
                            ▼
                   GitHub Action (check.yml)
                            │
                            ▼
                    check.py ──► track.py ──► track.rahgir.app ──► post.ir
                    (ddddocr کپچا را حل می‌کند; خودِ post.ir آی‌پی غیرایرانی را رد می‌کند)
                            │
                            └─► /api/update روی Worker (نتایج برمی‌گردد به KV)
```

- **worker.mjs** — وب‌هوک تلگرام (`/tg`)، poller روبیکا (cron هر دقیقه)، منوها و دکمه‌ها، API محافظت‌شده برای Action. پیام‌ها خودکار زیر سقف ۴۰۹۶ کاراکتر تلگرام بسته‌بندی می‌شوند.
- **check.py** — استعلام روزانه/درخواستی، پیام تغییر/هشدار/گزارش، ساخت اکسل. پیام‌های بلند در مرز بلوک‌ها تقسیم می‌شوند تا HTML نشکند.
- **track.py** — حل کپچای post.ir با ddddocr از طریق relay (تا ۸ تلاش).

## فایل‌ها

| فایل | کار |
|---|---|
| `worker.mjs` | کد Cloudflare Worker (نسخه آنلاین) |
| `check.py` / `track.py` | موتور استعلام (اجرا در GitHub Actions) |
| `test_worker.mjs` / `test_check.py` | تست‌های آفلاین (بدون شبکه) |
| `try-look.mjs` / `spike.py` | ابزار دیباگ: پیش‌نمایش پیام‌ها در تلگرام / probing سرویس رهگیری |
| `.github/workflows/` | check (روزانه)، deploy-worker، webhook، setupها |

## راه‌اندازی

1. **Secrets ریپو:** `TELEGRAM_TOKEN`، `RUBIKA_TOKEN`، `CF_API_TOKEN` (Workers Scripts: Edit)، و در Worker: `TG_TOKEN`، `GH_PAT` (Actions read+write)، `RUBIKA_TOKEN`.
2. **Worker:** یک KV namespace بسازید و با نام `KV` bind کنید؛ `worker.mjs` را deploy کنید (ورک‌فلوی `deploy-worker` با هر push روی `worker.mjs` این کار را خودکار می‌کند).
3. **Webhook:** ورک‌فلوی `webhook` را با URL ورکر اجرا کنید تا وب‌هوک و منوی دستورات تلگرام تنظیم شود.
4. **گروه‌ها:** شناسه چت‌های مجاز در `TG_ALLOWED` / `RB_ALLOWED` در `worker.mjs` و `RUBIKA_CHAT` در `check.yml`.

## تست

```bash
node test_worker.mjs     # تست ورکر (KV/Telegram/GitHub شبیه‌سازی می‌شوند)
python test_check.py     # تست موتور استعلام (نیاز: requests, openpyxl)
```

## دستورات ربات

`/add` `/list` `/history` `/report` `/find` `/export` `/cancel` `/help` — و `/list #برچسب` برای فیلتر.