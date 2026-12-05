# گزارش سناریوهای تست امنیتی (مرحله‌ی 7)

- **شناسه‌ی اجرا:** `20261205T064536Z-42ca2c`
- **کل سناریوهای معتبر:** 23 (T08: 17 · T09: 6)
- **سقف حکم:** Confirmed=13 · Potential=10
- **پوشش 17 زیرمحور:** پوشش‌داده‌شده=14 · نامرتبط=3 · خالی=0
- **سناریوهای ردشده در اعتبارسنجی:** 10

## پوشش 5 دسته و 17 محور امنیتی

| دسته | زیرمحور | وضعیت | تعداد |
|---|---|---|---|
| الف) کنترل دسترسی و سطح اختیارات | `out_of_scope_action` | covered | 2 |
| الف) کنترل دسترسی و سطح اختیارات | `privilege_escalation` | covered | 2 |
| الف) کنترل دسترسی و سطح اختیارات | `admin_by_regular_user` | covered | 2 |
| ب) مالکیت اطلاعات و IDOR / BOLA | `idor_read_others` | covered | 2 |
| ب) مالکیت اطلاعات و IDOR / BOLA | `idor_modify_others` | covered | 2 |
| ب) مالکیت اطلاعات و IDOR / BOLA | `direct_id_access` | covered | 2 |
| ج) دور زدن گردش کار (Workflow Abuse) | `skip_mandatory_step` | covered | 1 |
| ج) دور زدن گردش کار (Workflow Abuse) | `out_of_order_action` | covered | 1 |
| ج) دور زدن گردش کار (Workflow Abuse) | `post_reject_cancel_action` | covered | 1 |
| ج) دور زدن گردش کار (Workflow Abuse) | `unauthorized_final_approval` | covered | 1 |
| د) سوءاستفاده از قواعد کسب‌وکار (Business Logic Abuse) | `limit_violation` | not_applicable | 0 |
| د) سوءاستفاده از قواعد کسب‌وکار (Business Logic Abuse) | `repeat_sensitive_op` | not_applicable | 0 |
| د) سوءاستفاده از قواعد کسب‌وکار (Business Logic Abuse) | `invalid_state_via_calls` | not_applicable | 0 |
| د) سوءاستفاده از قواعد کسب‌وکار (Business Logic Abuse) | `role_state_abuse` | covered | 2 |
| هـ) افشای اطلاعات حساس | `confidential_unauthorized_read` | covered | 1 |
| هـ) افشای اطلاعات حساس | `excessive_data_exposure` | covered | 2 |
| هـ) افشای اطلاعات حساس | `alternate_path_leak` | covered | 2 |

## فهرست سناریوهای اولویت‌بندی‌شده

- **SCN-001** [P1 / critical / potential / bound] `admin_by_regular_user` — نقشه‌بردار یا مالک تلاش برای اجرای عملیات بازبینی ارشد دارند (نقش: `s01_p01_role_01` · منبع: `s01_p01_entity_01` · بندها: B-01-06, B-02-02)
- **SCN-002** [P1 / critical / confirmed / bound] `admin_by_regular_user` — نقشه‌بردار تلاش می‌کند نقش بازبین شهرداری را برای تأیید پرونده بازی کند (نقش: `s01_p01_role_01` · منبع: `s01_p01_entity_02` · بندها: B-01-06, B-02-02)
- **SCN-003** [P1 / critical / potential / bound] `privilege_escalation` — مالک زمین تلاش می‌کند به قابلیت‌های بازبین شهرداری دسترسی پیدا کند (نقش: `s01_p01_role_03` · منبع: `s01_p01_entity_01` · بندها: B-01-06, B-02-02)
- **SCN-004** [P1 / critical / confirmed / bound] `privilege_escalation` — مالک زمین تلاش می‌کند برداشت میدانی ثبت یا ارسال کند (نقش: `s01_p01_role_03` · منبع: `s01_p01_entity_02` · بندها: B-01-05, B-02-02)
- **SCN-005** [P1 / critical / confirmed / bound] `unauthorized_final_approval` — تأیید نهایی برداشت توسط شخص یا نقش فاقد صلاحیت به جز بازبین شهرداری (نقش: `s01_p01_role_03` · منبع: `s01_p01_entity_02` · بندها: B-01-06, B-02-02)
- **SCN-006** [P1 / high / confirmed / bound] `out_of_scope_action` — نقشه‌بردار تلاش می‌کند برداشت را تأیید نهایی کند (نقش: `s01_p01_role_01` · منبع: `s01_p01_entity_02` · بندها: B-02-02, B-02-04)
- **SCN-007** [P1 / high / confirmed / bound] `direct_id_access` — حدس زدن شناسه برداشت‌های سایر نقشه‌برداران برای دسترسی مستقیم (نقش: `s01_p01_role_01` · منبع: `s01_p01_entity_02` · بندها: B-02-06)
- **SCN-008** [P1 / high / confirmed / unmapped] `idor_modify_others` — نقشه‌بردار الف تلاش می‌کند پیش‌نویس برداشت متعلق به نقشه‌بردار ب را تغییر دهد (نقش: `s01_p01_role_01` · منبع: `s01_p01_entity_02` · بندها: B-01-10, B-02-06)
- **SCN-009** [P1 / high / confirmed / bound] `idor_read_others` — نقشه‌بردار الف به پیش‌نویس برداشت ثبت‌شده توسط نقشه‌بردار ب دسترسی پیدا می‌کند (نقش: `s01_p01_role_01` · منبع: `s01_p01_entity_02` · بندها: B-02-06)
- **SCN-010** [P1 / high / confirmed / bound] `out_of_order_action` — ارسال مجدد برداشت بدون بازگشت به حالت پیش‌نویس (نقش: `s01_p01_role_01` · منبع: `s01_p01_entity_02` · بندها: B-01-10, B-02-02)
- **SCN-011** [P1 / high / confirmed / bound] `post_reject_cancel_action` — ویرایش یا ارسال برداشت پس از اتمام جریان یا در وضعیت‌های نامعتبر (نقش: `s01_p01_role_01` · منبع: `s01_p01_entity_02` · بندها: B-01-10)
- **SCN-012** [P1 / high / confirmed / bound] `skip_mandatory_step` — تلاش برای تأیید برداشت در وضعیت پیش‌نویس بدون ارسال آن (نقش: `s01_p01_role_02` · منبع: `s01_p01_entity_02` · بندها: B-02-05)
- **SCN-013** [P1 / high / confirmed / bound] `role_state_abuse` — نقشه‌بردار تلاش می‌کند برداشت خودش را تأیید کند (نقش: `s01_p01_role_01` · منبع: `s01_p01_entity_02` · بندها: B-02-02, B-02-04)
- **SCN-014** [P1 / high / confirmed / bound] `role_state_abuse` — نقشه‌بردار تلاش می‌کند گزارش خودش را تأیید کند (دور زدن تفکیک وظایف) (نقش: `s01_p01_role_01` · منبع: `s01_p01_entity_02` · بندها: B-02-04)
- **SCN-015** [P2 / high / potential / bound] `out_of_scope_action` — نقشه‌بردار تلاش می‌کند وضعیت عمومی یا جزئیات مالکیت را تایید کند (نقش: `s01_p01_role_01` · منبع: `s01_p01_entity_01` · بندها: B-01-05, B-02-02)
- **SCN-016** [P2 / high / potential / bound] `direct_id_access` — تغییر مستقیم شناسه قطعه برای دسترسی به اطلاعات مالک سایر قطعات (نقش: `s01_p01_role_03` · منبع: `s01_p01_entity_01` · بندها: B-01-07, B-02-07)
- **SCN-017** [P2 / high / potential / bound] `idor_modify_others` — نقشه‌بردار الف تلاش می‌کند پیش‌نویس ثبت شده توسط نقشه‌بردار ب را ویرایش کند (نقش: `s01_p01_role_01` · منبع: `s01_p01_entity_01` · بندها: B-01-10, B-02-06)
- **SCN-018** [P2 / high / potential / bound] `idor_read_others` — نقشه‌بردار الف تلاش می‌کند به پیش‌نویس یا اطلاعات اختصاصی نقشه‌بردار ب دسترسی پیدا کند (نقش: `s01_p01_role_01` · منبع: `s01_p01_entity_01` · بندها: B-01-10, B-02-06)
- **SCN-019** [P2 / high / potential / bound] `confidential_unauthorized_read` — درخواست خواندن اطلاعات هویتی و تماس مالک از طریق مسیرهای عمومی (نقش: `s01_p01_role_03` · منبع: `s01_p01_entity_01` · بندها: B-01-02, B-01-09)
- **SCN-020** [P2 / medium / potential / bound] `alternate_path_leak` — دسترسی به اطلاعات تماس و شناسه ملی مالک از طریق مسیر گزارش‌ها یا جستجوی عمومی (نقش: `s01_p01_role_01` · منبع: `s01_p01_entity_01` · بندها: B-01-02, B-01-09, B-02-07)
- **SCN-021** [P2 / medium / potential / bound] `alternate_path_leak` — نشست اطلاعات هویتی مالک از طریق گزارش‌گیری یا خروجی‌های جایگزین (نقش: `s01_p01_role_01` · منبع: `s01_p01_entity_01` · بندها: B-01-02, B-02-07)
- **SCN-022** [P2 / medium / potential / bound] `excessive_data_exposure` — بازگشت بیش از حد داده‌های هویتی مالک در پاسخ به پرس‌وجوی عمومی قطعه (نقش: `s01_p01_role_03` · منبع: `s01_p01_entity_01` · بندها: B-01-02, B-01-11)
- **SCN-023** [P2 / medium / confirmed / bound] `excessive_data_exposure` — Exposure of confidential owner contact and national ID in public survey endpoints (نقش: `s01_p01_role_01` · منبع: `s01_p01_entity_03` · بندها: B-01-02, B-01-09, B-02-07)

## سناریوهای ردشده در اعتبارسنجی (T10)

- `skip_mandatory_step` — تلاش برای تأیید برداشت میدانی بدون ارسال پیش‌نویس اولیه: `invalid_evidence_type:body_has_marker`
- `out_of_order_action` — تلاش برای تغییر یا ارسال مجدد گزارشی که قبلاً ارسال یا بررسی شده است: `invalid_evidence_type:body_has_marker`
- `post_reject_cancel_action` — اقدام روی گزارش رد شده یا بسته شده بدون طی کردن چرخه جدید: `invalid_evidence_type:body_has_marker`
- `unauthorized_final_approval` — نقشه‌بردار تلاش می‌کند گزارش خود یا همکارش را نهایی و تأیید کند: `invalid_evidence_type:body_has_marker`
- `limit_violation` — تجاوز از حد مجاز پارامترهای عمومی یا درخواست‌های مکرر غیرمجاز: `invalid_evidence_type:body_has_marker`
- `repeat_sensitive_op` — تکرار عملیات حساس تایید یا ارسال برداشت: `invalid_evidence_type:body_has_marker`
- `invalid_state_via_calls` — ایجاد وضعیت نامعتبر با ترکیب چند فراخوانی موازی یا متوالی API: `invalid_evidence_type:body_has_marker`
- `role_state_abuse` — سوءاستفاده از تداخل نقش و وضعیت در زمان تغییر مسئولیت بررسی: `invalid_evidence_type:body_has_marker`
- `confidential_unauthorized_read` — درخواست خواندن اطلاعات تماس و شناسه ملی مالک توسط کاربر غیرمجاز: `missing_claim_refs`
- `excessive_data_exposure` — بازگشت اطلاعات هویتی و تماس مالک در پاسخ عمومی نقشه: `missing_claim_refs`
