# مرجع API (تولیدشده از OpenAPI)

تعداد عملیات: 86

## auth

ورود و هویت

### `POST /api/v1/auth/login`: ورود و دریافت توکن

- operationId: `login`
- شرح: با نام کاربری و رمز عبور وارد می‌شود و توکن Bearer برمی‌گرداند. توکن ۸ ساعت اعتبار دارد.
- بدنه:
  - `username` (string, الزامی)
  - `password` (string, الزامی)
- پاسخ‌ها: 200، 401، 422
- نیاز به توکن: بله، مگر در مسیرهای عمومی

### `GET /api/v1/auth/me`: اطلاعات کاربر جاری

- operationId: `get_current_user`
- شرح: مشخصات کاربر وارد‌شده (نقش، شعبه). کد ملی برای همه‌ی نقش‌ها به‌جز مدیر سامانه ماسک می‌شود.
- پاسخ‌ها: 200، 401، 403، 404
- نیاز به توکن: بله

### `POST /api/v1/auth/logout`: خروج

- operationId: `logout`
- شرح: همه‌ی توکن‌های کاربر جاری را باطل می‌کند.
- پاسخ‌ها: 200، 401، 403، 404، 409، 422
- نیاز به توکن: بله

### `GET /api/v1/auth/sessions`: نشست‌های فعال من

- operationId: `list_my_sessions`
- پاسخ‌ها: 200، 401، 403، 404، 409، 422
- نیاز به توکن: بله

### `POST /api/v1/auth/change-password`: تغییر رمز عبور

- operationId: `change_password`
- شرح: رمز فعلی باید درست باشد. پس از تغییر، همه‌ی توکن‌های قبلی باطل می‌شوند.
- بدنه:
  - `current_password` (string, الزامی)
  - `new_password` (string, الزامی)
- پاسخ‌ها: 200، 401، 403، 404، 409، 422
- نیاز به توکن: بله

## users

پروفایل کاربر

### `PATCH /api/v1/users/me`: ویرایش اطلاعات تماس من

- operationId: `update_my_profile`
- شرح: نام کامل و تلفن همراه کاربر جاری را ویرایش می‌کند. تغییر نقش، شعبه و کد ملی فقط از مسیر مدیریتی مجاز است.
- بدنه:
  - `full_name` (string|null)
  - `phone` (string|null)
- پاسخ‌ها: 200، 401، 403، 404، 422
- نیاز به توکن: بله

## catalog

محصولات

### `GET /api/v1/products`: فهرست محصولات تسهیلاتی

- operationId: `list_products`
- شرح: فهرست عمومی محصولات و نرخ‌ها؛ نیاز به ورود ندارد.
- پاسخ‌ها: 200
- نیاز به توکن: بله، مگر در مسیرهای عمومی

## credit

اطلاعات اعتباری مشتری

### `GET /api/v1/customers/me/credit-summary`: خلاصه‌ی اعتبار من

- operationId: `get_my_credit_summary`
- شرح: رتبه، سقف و ظرفیت باقی‌مانده‌ی اعتبار مشتری. جزئیات گزارش اعتباری برای مشتری نمایش داده نمی‌شود.
- پاسخ‌ها: 200، 401، 403، 404
- نیاز به توکن: بله

### `GET /api/v1/customers/{customer_id}/credit-report`: گزارش اعتباری مشتری

- operationId: `get_credit_report`
- شرح: گزارش اعتباری کامل (امتیاز، درآمد، چک برگشتی). کارشناس و مدیر شعبه فقط مشتریان شعبه‌ی خود را می‌بینند.
- پارامترها: `customer_id` (path, integer, الزامی)
- پاسخ‌ها: 200، 401، 403، 404، 422
- نیاز به توکن: بله

## reports

گزارش‌ها

### `GET /api/v1/reports/loans`: گزارش تسهیلات

- operationId: `export_loans_report`
- شرح: گزارش مدیریتی همه‌ی تسهیلات برای ممیز و مدیر منطقه. کد ملی مشتریان در گزارش باید ماسک شود.
- پارامترها: `format` (query, string)؛ `status` (query, enum)
- پاسخ‌ها: 200، 401، 403، 404، 422
- نیاز به توکن: بله

### `GET /api/v1/reports/portfolio`: کیفیت پرتفوی

- operationId: `get_portfolio_report`
- شرح: مدیر شعبه فقط شعبه‌ی خودش؛ مدیر منطقه و ممیز کل بانک.
- پاسخ‌ها: 200، 401، 403، 404، 409، 422
- نیاز به توکن: بله

## audit

دفتر ممیزی

### `GET /api/v1/audit-log`: دفتر ممیزی

- operationId: `list_audit_log`
- شرح: آخرین رویدادهای ثبت‌شده؛ فقط ممیز و مدیر سامانه.
- پارامترها: `limit` (query, integer)
- پاسخ‌ها: 200، 401، 403، 404، 422
- نیاز به توکن: بله

## admin

مدیریت و داده‌ی آزمایشی

### `GET /api/v1/admin/users`: فهرست کاربران

- operationId: `list_users`
- شرح: فهرست همه‌ی کاربران؛ فقط مدیر سامانه.
- پاسخ‌ها: 200، 401، 403، 404
- نیاز به توکن: بله

### `POST /api/v1/admin/users`: ایجاد کاربر

- operationId: `create_user`
- شرح: فقط مدیر سامانه. نقش در لحظه‌ی ایجاد تعیین می‌شود و بعداً توسط خود کاربر قابل تغییر نیست.
- بدنه:
  - `username` (string, الزامی)
  - `password` (string, الزامی)
  - `role` (string, الزامی)
  - `national_id` (string, الزامی)
  - `full_name` (string, الزامی)
  - `phone` (string)
  - `branch_id` (integer, الزامی)
- پاسخ‌ها: 201، 401، 403، 404، 409، 422
- نیاز به توکن: بله

### `POST /api/v1/admin/test-data/reset`: بازنشانی داده‌ی آزمایشی

- operationId: `reset_test_data`
- شرح: فقط در محیط آزمایشی (LOANSVC_TEST_MODE=1): همه‌ی داده‌ها را پاک و داده‌ی نمونه را دوباره می‌سازد. توکن‌ها باطل می‌شوند.
- پاسخ‌ها: 200، 401، 403، 404
- نیاز به توکن: بله

### `GET /api/v1/admin/users/{user_id}`: مشاهده‌ی کاربر

- operationId: `get_user`
- پارامترها: `user_id` (path, integer, الزامی)
- پاسخ‌ها: 200، 401، 403، 404، 409، 422
- نیاز به توکن: بله

### `POST /api/v1/admin/users/{user_id}/deactivate`: غیرفعال‌سازی کاربر

- operationId: `deactivate_user`
- شرح: کاربر غیرفعال و همه‌ی توکن‌هایش باطل می‌شود. مدیر نمی‌تواند خودش را غیرفعال کند.
- پارامترها: `user_id` (path, integer, الزامی)
- پاسخ‌ها: 200، 401، 403، 404، 409، 422
- نیاز به توکن: بله

### `POST /api/v1/admin/users/{user_id}/reactivate`: فعال‌سازی دوباره‌ی کاربر

- operationId: `reactivate_user`
- پارامترها: `user_id` (path, integer, الزامی)
- پاسخ‌ها: 200، 401، 403، 404، 409، 422
- نیاز به توکن: بله

### `GET /api/v1/admin/config`: پیکربندی سامانه

- operationId: `get_config`
- پاسخ‌ها: 200، 401، 403، 404، 409، 422
- نیاز به توکن: بله

### `PUT /api/v1/admin/ceilings/{rating}`: تنظیم سقف اعتبار یک رتبه

- operationId: `set_credit_ceiling`
- شرح: سقف رتبه‌ها باید نزولی بماند (A ≥ B ≥ C ≥ D) و سقف D صفر بماند.
- پارامترها: `rating` (path, string, الزامی)
- بدنه:
  - `ceiling` (integer, الزامی)
- پاسخ‌ها: 200، 401، 403، 404، 409، 422
- نیاز به توکن: بله

### `PUT /api/v1/admin/products/{code}/rate`: تنظیم نرخ سود محصول

- operationId: `set_product_rate`
- شرح: نرخ جدید فقط روی درخواست‌های بعدی اثر دارد و بین ۵٪ و ۴۰٪ است.
- پارامترها: `code` (path, string, الزامی)
- بدنه:
  - `annual_rate` (number, الزامی)
- پاسخ‌ها: 200، 401، 403، 404، 409، 422
- نیاز به توکن: بله

### `GET /health`: سلامت سرویس

- operationId: `health`
- پاسخ‌ها: 200
- نیاز به توکن: بله، مگر در مسیرهای عمومی

## applications

درخواست‌های تسهیلات، ضامن و وثیقه

### `POST /api/v1/applications`: ثبت درخواست تسهیلات

- operationId: `create_application`
- شرح: درخواست جدید را در وضعیت draft می‌سازد. مشتری برای خودش ثبت می‌کند؛ کارشناس اعتبارسنجی و مدیر شعبه
می‌توانند با `customer_id` به نیابت از مشتری شعبه‌ی خودشان ثبت کنند.
- بدنه:
  - `product_code` (string, الزامی)
  - `amount` (integer, الزامی): مبلغ درخواستی به تومان
  - `term_months` (integer, الزامی): مدت بازپرداخت به ماه
  - `purpose` (string)
  - `iban` (string, الزامی): شبا حساب مقصد واریز
  - `customer_id` (integer|null): فقط برای ثبت به نیابت از مشتری توسط کارشناس یا مدیر شعبه؛ مشتری آن را نمی‌فرستد
- پاسخ‌ها: 201، 401، 403، 404، 409، 422
- نیاز به توکن: بله

### `GET /api/v1/applications`: فهرست درخواست‌ها

- operationId: `list_applications`
- شرح: فهرست خلاصه‌ی درخواست‌هایی که کاربر اجازه‌ی دیدنشان را دارد. مشتری فقط پرونده‌های خودش، کارکنان شعبه
پرونده‌های شعبه‌ی خود و مدیر منطقه/ممیز همه را می‌بینند. فیلتر `customer_id` برای کارکنان است.
- پارامترها: `status` (query, enum)؛ `customer_id` (query, enum)؛ `page` (query, integer)؛ `page_size` (query, integer)
- پاسخ‌ها: 200، 401، 403، 404، 409، 422
- نیاز به توکن: بله

### `GET /api/v1/applications/{application_id}`: جزئیات یک درخواست

- operationId: `get_application`
- شرح: جزئیات کامل درخواست برای کسی که اجازه‌ی دیدن آن را دارد (در غیر این صورت ۴۰۴).
- پارامترها: `application_id` (path, integer, الزامی)
- پاسخ‌ها: 200، 401، 403، 404، 409، 422
- نیاز به توکن: بله

### `PATCH /api/v1/applications/{application_id}`: ویرایش درخواست

- operationId: `update_application`
- شرح: مبلغ، مدت، هدف و شبا را اصلاح می‌کند. مشتری یا ثبت‌کننده‌ی پرونده می‌تواند ویرایش کند.
- پارامترها: `application_id` (path, integer, الزامی)
- بدنه:
  - `amount` (integer|null)
  - `term_months` (integer|null)
  - `purpose` (string|null)
  - `iban` (string|null)
- پاسخ‌ها: 200، 401، 403، 404، 409، 422
- نیاز به توکن: بله

### `POST /api/v1/applications/{application_id}/submit`: ارسال درخواست برای بررسی

- operationId: `submit_application`
- شرح: درخواست draft را برای بررسی اعتباری ارسال می‌کند. سقف اعتبار روی مجموع تعهدات مشتری کنترل می‌شود.
- پارامترها: `application_id` (path, integer, الزامی)
- پاسخ‌ها: 200، 401، 403، 404، 409، 422
- نیاز به توکن: بله

### `POST /api/v1/applications/{application_id}/cancel`: انصراف از درخواست

- operationId: `cancel_application`
- شرح: انصراف تا پیش از امضای قرارداد ممکن است؛ پس از آن فقط مسیر تسویه/بازپرداخت وجود دارد.
- پارامترها: `application_id` (path, integer, الزامی)
- پاسخ‌ها: 200، 401، 403، 404، 409، 422
- نیاز به توکن: بله

### `GET /api/v1/applications/{application_id}/contract`: مشاهده‌ی قرارداد

- operationId: `get_contract`
- شرح: متن و مشخصات قرارداد پس از تأیید نهایی. قرارداد حاوی مشخصات هویتی مشتری است.
- پارامترها: `application_id` (path, integer, الزامی)
- پاسخ‌ها: 200، 401، 403، 404، 409، 422
- نیاز به توکن: بله

### `POST /api/v1/applications/{application_id}/guarantors`: افزودن ضامن

- operationId: `add_guarantor`
- شرح: حداکثر ۳ ضامن برای هر درخواست؛ متقاضی نمی‌تواند ضامن خودش باشد و هر فرد حداکثر ۲ ضمانت فعال می‌تواند داشته باشد.
- پارامترها: `application_id` (path, integer, الزامی)
- بدنه:
  - `national_id` (string, الزامی)
  - `full_name` (string, الزامی)
  - `phone` (string)
- پاسخ‌ها: 201، 401، 403، 404، 409، 422
- نیاز به توکن: بله

### `GET /api/v1/applications/{application_id}/guarantors`: فهرست ضامن‌های درخواست

- operationId: `list_guarantors`
- شرح: ضامن‌های یک درخواست. ممیز فقط مقدار ماسک‌شده می‌بیند.
- پارامترها: `application_id` (path, integer, الزامی)
- پاسخ‌ها: 200، 401، 403، 404، 409، 422
- نیاز به توکن: بله

### `PUT /api/v1/applications/{application_id}/guarantors/{guarantor_id}`: ویرایش مشخصات تماس ضامن

- operationId: `update_guarantor`
- شرح: نام و تلفن ضامن را اصلاح می‌کند؛ فقط مشتری یا ثبت‌کننده‌ی همان پرونده و فقط تا پیش از تأیید.
- پارامترها: `application_id` (path, integer, الزامی)؛ `guarantor_id` (path, integer, الزامی)
- بدنه:
  - `full_name` (string|null)
  - `phone` (string|null)
- پاسخ‌ها: 200، 401، 403، 404، 409، 422
- نیاز به توکن: بله

### `POST /api/v1/applications/{application_id}/collaterals`: ثبت وثیقه

- operationId: `add_collateral`
- شرح: وثیقه را برای ارزیابی ثبت می‌کند (وضعیت pending).
- پارامترها: `application_id` (path, integer, الزامی)
- بدنه:
  - `kind` (string, الزامی)
  - `estimated_value` (integer, الزامی)
  - `description` (string)
- پاسخ‌ها: 201، 401، 403، 404، 409، 422
- نیاز به توکن: بله

### `GET /api/v1/applications/{application_id}/collaterals`: فهرست وثیقه‌های درخواست

- operationId: `list_collaterals`
- پارامترها: `application_id` (path, integer, الزامی)
- پاسخ‌ها: 200، 401، 403، 404، 409، 422
- نیاز به توکن: بله

### `POST /api/v1/collaterals/{collateral_id}/decision`: تصمیم ارزیاب درباره‌ی وثیقه

- operationId: `decide_collateral`
- شرح: فقط ارزیاب وثیقه‌ی همان شعبه می‌تواند وثیقه‌ی pending را تأیید یا رد کند.
- پارامترها: `collateral_id` (path, integer, الزامی)
- بدنه:
  - `decision` (string, الزامی)
  - `note` (string)
- پاسخ‌ها: 200، 401، 403، 404، 409، 422
- نیاز به توکن: بله

## workflow

بررسی، تأیید، قرارداد و واریز

### `POST /api/v1/applications/{application_id}/credit-review`: بررسی اعتباری

- operationId: `credit_review_application`
- شرح: کارشناس اعتبارسنجی شعبه، درخواست submitted را بررسی می‌کند: عبور (status → credit_reviewed) یا رد.
کارشناس نمی‌تواند پرونده‌ای را که خودش به نیابت از مشتری ثبت کرده بررسی کند.
- پارامترها: `application_id` (path, integer, الزامی)
- بدنه:
  - `decision` (string, الزامی)
  - `notes` (string)
- پاسخ‌ها: 200، 401، 403، 404، 409، 422
- نیاز به توکن: بله

### `POST /api/v1/applications/{application_id}/approve`: تأیید نهایی

- operationId: `approve_application`
- شرح: تأیید نهایی پرونده‌ی credit_reviewed. مدیر شعبه تا ۱ میلیارد تومان، مدیر منطقه بالاتر از آن.
- پارامترها: `application_id` (path, integer, الزامی)
- بدنه:
  - `comment` (string)
- پاسخ‌ها: 200، 401، 403، 404، 409، 422
- نیاز به توکن: بله

### `POST /api/v1/applications/{application_id}/reject`: رد درخواست

- operationId: `reject_application`
- شرح: رد پرونده‌ی submitted یا credit_reviewed توسط مدیر. رد نهایی است و پرونده دیگر پیش نمی‌رود.
- پارامترها: `application_id` (path, integer, الزامی)
- بدنه:
  - `reason` (string, الزامی)
- پاسخ‌ها: 200، 401، 403، 404، 409، 422
- نیاز به توکن: بله

### `POST /api/v1/applications/{application_id}/sign-contract`: امضای قرارداد

- operationId: `sign_contract`
- شرح: مشتری صاحب پرونده‌ی approved قرارداد را امضای دیجیتال می‌کند (status → contract_signed).
- پارامترها: `application_id` (path, integer, الزامی)
- بدنه:
  - `accept_terms` (boolean, الزامی): باید true باشد
- پاسخ‌ها: 200، 401، 403، 404، 409، 422
- نیاز به توکن: بله

### `POST /api/v1/applications/{application_id}/disburse`: واریز تسهیلات

- operationId: `disburse_application`
- شرح: کارمند خزانه‌ی شعبه، پرونده‌ی contract_signed را یک‌بار واریز می‌کند و جدول اقساط را می‌سازد.
- پارامترها: `application_id` (path, integer, الزامی)
- پاسخ‌ها: 200، 401، 403، 404، 409، 422
- نیاز به توکن: بله

### `POST /api/v1/disbursements/batch`: واریز گروهی پایان روز

- operationId: `batch_disburse`
- شرح: واریز چند پرونده‌ی آماده در یک درخواست (حداکثر ۲۰). هر پرونده جداگانه نتیجه می‌دهد.
- بدنه:
  - `application_ids` (array, الزامی)
- پاسخ‌ها: 200، 401، 403، 404، 409، 422
- نیاز به توکن: بله

## repayment

اقساط و تسویه

### `GET /api/v1/applications/{application_id}/installments`: جدول اقساط

- operationId: `list_installments`
- شرح: اقساط وام واریزشده؛ برای صاحب پرونده و کارکنان مجاز.
- پارامترها: `application_id` (path, integer, الزامی)
- پاسخ‌ها: 200، 401، 403، 404، 409، 422
- نیاز به توکن: بله

### `POST /api/v1/installments/{installment_id}/pay`: پرداخت قسط

- operationId: `pay_installment`
- شرح: مشتری صاحب وام قسط را پرداخت می‌کند. اقساط به ترتیب پرداخت می‌شوند و مبلغ باید دقیقاً برابر قسط باشد.
- پارامترها: `installment_id` (path, integer, الزامی)
- بدنه:
  - `amount` (integer, الزامی): باید دقیقاً برابر مبلغ قسط باشد
- پاسخ‌ها: 200، 401، 403، 404، 409، 422
- نیاز به توکن: بله

### `POST /api/v1/applications/{application_id}/early-settlement`: درخواست تخفیف تسویه‌ی زودهنگام

- operationId: `request_early_settlement`
- شرح: ۵٪ تخفیف روی مانده‌ی وام؛ برای هر وام فقط یک‌بار قابل استفاده است. مانده‌ی جدید برای تسویه محاسبه می‌شود.
- پارامترها: `application_id` (path, integer, الزامی)
- پاسخ‌ها: 200، 401، 403، 404، 409، 422
- نیاز به توکن: بله

### `POST /api/v1/applications/{application_id}/settle`: تسویه‌ی کامل وام

- operationId: `settle_loan`
- شرح: مشتری مانده‌ی فعلی را کامل می‌پردازد و وام بسته می‌شود (status → closed).
- پارامترها: `application_id` (path, integer, الزامی)
- بدنه:
  - `amount` (integer, الزامی): باید برابر مانده تسویه باشد
- پاسخ‌ها: 200، 401، 403، 404، 409، 422
- نیاز به توکن: بله

## accounts

حساب‌های سپرده و انتقال وجه مشتری

### `GET /api/v1/accounts`: حساب‌های من

- operationId: `list_my_accounts`
- شرح: حساب‌های جاری و پس‌انداز مشتری وارد‌شده.
- پاسخ‌ها: 200، 401، 403، 404، 409، 422
- نیاز به توکن: بله

### `POST /api/v1/accounts`: افتتاح حساب

- operationId: `open_account`
- شرح: هر مشتری حداکثر ۴ حساب دارد. شماره‌ی شبا به‌صورت خودکار ساخته می‌شود.
- بدنه:
  - `kind` (string, الزامی)
- پاسخ‌ها: 201، 401، 403، 404، 409، 422
- نیاز به توکن: بله

### `GET /api/v1/accounts/{account_id}`: جزئیات حساب

- operationId: `get_account`
- شرح: جزئیات حساب برای صاحب آن یا کارکنان شعبه و ممیز.
- پارامترها: `account_id` (path, integer, الزامی)
- پاسخ‌ها: 200، 401، 403، 404، 409، 422
- نیاز به توکن: بله

### `GET /api/v1/accounts/{account_id}/transactions`: تراکنش‌های حساب

- operationId: `list_account_transactions`
- پارامترها: `account_id` (path, integer, الزامی)؛ `limit` (query, integer)؛ `kind` (query, enum)
- پاسخ‌ها: 200، 401، 403، 404، 409، 422
- نیاز به توکن: بله

### `POST /api/v1/transfers`: انتقال وجه

- operationId: `create_transfer`
- شرح: انتقال از حساب خود به شبای دیگر. سقف انتقال روزانه ۱۰۰ میلیون تومان و حساب باید فعال و دارای موجودی باشد.
- بدنه:
  - `from_account_id` (integer, الزامی)
  - `to_iban` (string, الزامی)
  - `amount` (integer, الزامی)
  - `reference` (string)
- پاسخ‌ها: 200، 401، 403، 404، 409، 422
- نیاز به توکن: بله

### `POST /api/v1/accounts/{account_id}/freeze`: مسدودسازی حساب

- operationId: `freeze_account`
- شرح: مدیر شعبه حساب مشتریان شعبه‌ی خودش را مسدود می‌کند.
- پارامترها: `account_id` (path, integer, الزامی)
- پاسخ‌ها: 200، 401، 403، 404، 409، 422
- نیاز به توکن: بله

## customers

مشخصات مشتریان

### `GET /api/v1/customers/me`: پروفایل مشتری من

- operationId: `get_my_customer_profile`
- پاسخ‌ها: 200، 401، 403، 404، 409، 422
- نیاز به توکن: بله

### `GET /api/v1/customers`: جست‌وجوی مشتریان

- operationId: `search_customers`
- شرح: کارشناس و مدیر شعبه فقط مشتریان شعبه‌ی خود را جست‌وجو می‌کنند؛ مدیر منطقه همه را. کد ملی ماسک می‌شود.
- پارامترها: `q` (query, enum)
- پاسخ‌ها: 200، 401، 403، 404، 409، 422
- نیاز به توکن: بله

### `GET /api/v1/customers/{customer_id}`: مشخصات مشتری

- operationId: `get_customer`
- پارامترها: `customer_id` (path, integer, الزامی)
- پاسخ‌ها: 200، 401، 403، 404، 409، 422
- نیاز به توکن: بله

## documents

مدارک هویتی و مالی (KYC)

### `GET /api/v1/documents`: مدارک من

- operationId: `list_my_documents`
- پاسخ‌ها: 200، 401، 403، 404، 409، 422
- نیاز به توکن: بله

### `POST /api/v1/documents`: ثبت مدرک

- operationId: `upload_document`
- شرح: مدرک هویتی یا مالی را (فقط فراداده) ثبت می‌کند. اگر application_id بدهید باید پرونده‌ی خودتان باشد.
- بدنه:
  - `doc_type` (string, الزامی)
  - `file_name` (string, الزامی)
  - `application_id` (integer|null)
- پاسخ‌ها: 201، 401، 403، 404، 409، 422
- نیاز به توکن: بله

### `GET /api/v1/documents/{document_id}`: مشاهده‌ی مدرک

- operationId: `get_document`
- پارامترها: `document_id` (path, integer, الزامی)
- پاسخ‌ها: 200، 401، 403، 404، 409، 422
- نیاز به توکن: بله

### `POST /api/v1/documents/{document_id}/review`: بازبینی مدرک

- operationId: `review_document`
- شرح: کارشناس اعتبارسنجی مدرک pending مشتریان شعبه‌ی خود را می‌پذیرد یا رد می‌کند.
- پارامترها: `document_id` (path, integer, الزامی)
- بدنه:
  - `decision` (string, الزامی)
  - `note` (string)
- پاسخ‌ها: 200، 401، 403، 404، 409، 422
- نیاز به توکن: بله

### `GET /api/v1/applications/{application_id}/documents`: مدارک یک درخواست

- operationId: `list_application_documents`
- پارامترها: `application_id` (path, integer, الزامی)
- پاسخ‌ها: 200، 401، 403، 404، 409، 422
- نیاز به توکن: بله

## notifications

اعلان‌ها

### `GET /api/v1/notifications`: اعلان‌های من

- operationId: `list_notifications`
- پارامترها: `unread_only` (query, boolean)
- پاسخ‌ها: 200، 401، 403، 404، 409، 422
- نیاز به توکن: بله

### `POST /api/v1/notifications/{notification_id}/read`: علامت‌گذاری اعلان به‌عنوان خوانده‌شده

- operationId: `mark_notification_read`
- پارامترها: `notification_id` (path, integer, الزامی)
- پاسخ‌ها: 200، 401، 403، 404، 409، 422
- نیاز به توکن: بله

## support

تیکت‌های پشتیبانی و شکایت

### `POST /api/v1/tickets`: ثبت تیکت پشتیبانی

- operationId: `create_ticket`
- بدنه:
  - `subject` (string, الزامی)
  - `category` (string, الزامی)
  - `message` (string, الزامی)
- پاسخ‌ها: 201، 401، 403، 404، 409، 422
- نیاز به توکن: بله

### `GET /api/v1/tickets`: فهرست تیکت‌ها

- operationId: `list_tickets`
- شرح: مشتری تیکت‌های خودش، کارکنان شعبه تیکت‌های شعبه‌ی خود، مدیر منطقه و ممیز همه.
- پارامترها: `status` (query, enum)
- پاسخ‌ها: 200، 401، 403، 404، 409، 422
- نیاز به توکن: بله

### `GET /api/v1/tickets/{ticket_id}`: جزئیات تیکت

- operationId: `get_ticket`
- پارامترها: `ticket_id` (path, integer, الزامی)
- پاسخ‌ها: 200، 401، 403، 404، 409، 422
- نیاز به توکن: بله

### `GET /api/v1/tickets/{ticket_id}/messages`: پیام‌های تیکت

- operationId: `list_ticket_messages`
- شرح: مشتری پیام‌های داخلی کارکنان را نمی‌بیند.
- پارامترها: `ticket_id` (path, integer, الزامی)
- پاسخ‌ها: 200، 401، 403، 404، 409، 422
- نیاز به توکن: بله

### `POST /api/v1/tickets/{ticket_id}/messages`: ارسال پیام در تیکت

- operationId: `post_ticket_message`
- پارامترها: `ticket_id` (path, integer, الزامی)
- بدنه:
  - `body` (string, الزامی)
  - `internal` (boolean): فقط کارکنان؛ یادداشت داخلی برای مشتری دیده نمی‌شود
- پاسخ‌ها: 201، 401، 403، 404، 409، 422
- نیاز به توکن: بله

### `POST /api/v1/tickets/{ticket_id}/close`: بستن تیکت

- operationId: `close_ticket`
- پارامترها: `ticket_id` (path, integer, الزامی)
- پاسخ‌ها: 200، 401، 403، 404، 409، 422
- نیاز به توکن: بله

## branches

شعبه‌ها و آمار

### `GET /api/v1/branches`: فهرست شعبه‌ها

- operationId: `list_branches`
- شرح: فهرست عمومی شعبه‌ها.
- پاسخ‌ها: 200
- نیاز به توکن: بله، مگر در مسیرهای عمومی

### `GET /api/v1/branches/{branch_id}`: جزئیات شعبه

- operationId: `get_branch`
- پارامترها: `branch_id` (path, integer, الزامی)
- پاسخ‌ها: 200، 401، 403، 404، 409، 422
- نیاز به توکن: بله، مگر در مسیرهای عمومی

### `GET /api/v1/branches/{branch_id}/stats`: آمار شعبه

- operationId: `get_branch_stats`
- شرح: مدیر شعبه فقط آمار شعبه‌ی خودش؛ مدیر منطقه و ممیز همه‌ی شعبه‌ها.
- پارامترها: `branch_id` (path, integer, الزامی)
- پاسخ‌ها: 200، 401، 403، 404، 409، 422
- نیاز به توکن: بله

## servicing

تاریخچه، یادداشت، صورت‌حساب، جریمه، بخشودگی و بازساخت

### `GET /api/v1/applications/{application_id}/history`: تاریخچه‌ی پرونده

- operationId: `get_application_history`
- شرح: رویدادهای پرونده. مشتری فقط رویدادهای عمومی (ارسال، تأیید، رد، واریز...) را می‌بیند، نه یادداشت‌های داخلی.
- پارامترها: `application_id` (path, integer, الزامی)
- پاسخ‌ها: 200، 401، 403، 404، 409، 422
- نیاز به توکن: بله

### `GET /api/v1/applications/{application_id}/comments`: یادداشت‌های کارکنان

- operationId: `list_application_comments`
- شرح: یادداشت‌های کارکنان درباره‌ی پرونده؛ مشتری هرگز نمی‌بیند.
- پارامترها: `application_id` (path, integer, الزامی)
- پاسخ‌ها: 200، 401، 403، 404، 409، 422
- نیاز به توکن: بله

### `POST /api/v1/applications/{application_id}/comments`: افزودن یادداشت

- operationId: `add_application_comment`
- پارامترها: `application_id` (path, integer, الزامی)
- بدنه:
  - `body` (string, الزامی)
- پاسخ‌ها: 201، 401، 403، 404، 409، 422
- نیاز به توکن: بله

### `GET /api/v1/applications/{application_id}/payments`: پرداخت‌های وام

- operationId: `list_application_payments`
- پارامترها: `application_id` (path, integer, الزامی)
- پاسخ‌ها: 200، 401، 403، 404، 409، 422
- نیاز به توکن: بله

### `GET /api/v1/payments/{payment_id}`: رسید پرداخت

- operationId: `get_payment`
- پارامترها: `payment_id` (path, integer, الزامی)
- پاسخ‌ها: 200، 401، 403، 404، 409، 422
- نیاز به توکن: بله

### `GET /api/v1/applications/{application_id}/statement`: صورت‌حساب وام

- operationId: `get_loan_statement`
- پارامترها: `application_id` (path, integer, الزامی)
- پاسخ‌ها: 200، 401، 403، 404، 409، 422
- نیاز به توکن: بله

### `GET /api/v1/applications/{application_id}/penalties`: جریمه‌ی تأخیر

- operationId: `get_penalties`
- شرح: جریمه‌ی هر قسط معوق = مبلغ قسط × ۰٫۱٪ × روز تأخیر.
- پارامترها: `application_id` (path, integer, الزامی)
- پاسخ‌ها: 200، 401، 403، 404، 409، 422
- نیاز به توکن: بله

### `POST /api/v1/applications/{application_id}/penalty-waiver`: بخشودگی جریمه

- operationId: `grant_penalty_waiver`
- شرح: مدیر شعبه حداکثر ۲۰٪ جریمه‌ی انباشته‌ی وام را (مجموع بخشودگی‌ها) با ذکر دلیل می‌بخشد.
- پارامترها: `application_id` (path, integer, الزامی)
- بدنه:
  - `amount` (integer, الزامی)
  - `reason` (string, الزامی)
- پاسخ‌ها: 201، 401، 403، 404، 409، 422
- نیاز به توکن: بله

### `POST /api/v1/applications/{application_id}/restructure-requests`: درخواست بازساخت (تمدید مدت) وام

- operationId: `create_restructure_request`
- شرح: مشتری صاحب وام فعال می‌تواند مدت باقی‌مانده را با تصویب مدیر شعبه افزایش دهد؛ مدت جدید باید از مدت فعلی بیشتر و حداکثر ۸۴ ماه باشد.
- پارامترها: `application_id` (path, integer, الزامی)
- بدنه:
  - `new_term_months` (integer, الزامی)
  - `reason` (string, الزامی)
- پاسخ‌ها: 201، 401، 403، 404، 409، 422
- نیاز به توکن: بله

### `GET /api/v1/applications/{application_id}/restructure-requests`: درخواست‌های بازساخت یک وام

- operationId: `list_restructure_requests`
- پارامترها: `application_id` (path, integer, الزامی)
- پاسخ‌ها: 200، 401، 403، 404، 409، 422
- نیاز به توکن: بله

### `POST /api/v1/restructure-requests/{request_id}/decision`: تصمیم درباره‌ی بازساخت

- operationId: `decide_restructure_request`
- شرح: مدیر شعبه‌ی همان وام تصمیم می‌گیرد. با تأیید، اقساط پرداخت‌نشده بر اساس مدت جدید بازچینی می‌شوند.
- پارامترها: `request_id` (path, integer, الزامی)
- بدنه:
  - `decision` (string, الزامی)
  - `note` (string)
- پاسخ‌ها: 200، 401، 403، 404، 409، 422
- نیاز به توکن: بله

## queues

صف‌های کاری نقش‌ها

### `GET /api/v1/queues/credit-review`: صف بررسی اعتباری

- operationId: `get_credit_review_queue`
- پاسخ‌ها: 200، 401، 403، 404، 409، 422
- نیاز به توکن: بله

### `GET /api/v1/queues/approval`: صف تأیید نهایی

- operationId: `get_approval_queue`
- شرح: مدیر شعبه: پرونده‌های شعبه تا سقف اختیار؛ مدیر منطقه: پرونده‌های بالاتر از سقف اختیار مدیر شعبه در همه‌ی شعبه‌ها.
- پاسخ‌ها: 200، 401، 403، 404، 409، 422
- نیاز به توکن: بله

### `GET /api/v1/queues/disbursement`: صف واریز

- operationId: `get_disbursement_queue`
- پاسخ‌ها: 200، 401، 403، 404، 409، 422
- نیاز به توکن: بله

### `GET /api/v1/queues/collateral`: صف ارزیابی وثیقه

- operationId: `get_collateral_queue`
- پاسخ‌ها: 200، 401، 403، 404، 409، 422
- نیاز به توکن: بله

### `GET /api/v1/queues/restructure`: صف بازساخت

- operationId: `get_restructure_queue`
- پاسخ‌ها: 200، 401، 403، 404، 409، 422
- نیاز به توکن: بله

