# JobHunter v2 - دليل التشغيل خطوة بخطوة

الدليل ده بيشرح تجهيز المشروع من الصفر، من إنشاء الإيميلات والحسابات لحد أول تشغيل ناجح.
الشرح بالمصري، والأوامر وأسماء الأزرار في الواجهات بالإنجليزي زي ما هي بالظبط.

> **قبل أول تشغيل:** شغّل `python -m jobhunter.main validate-companies` من جهازك أو من Actions عشان تتأكد إن الـ slugs بتاعة الشركات صح.

## قبل ما تبدأ: الصورة العامة

- المشروع بيشتغل كله على **GitHub Actions** من غير سيرفر خاص بيك.
- **cron-job.org** بيبعت طلب كل 30 دقيقة (من 8 الصبح لـ 11:30 بالليل بتوقيت القاهرة) لـ GitHub، فـ GitHub بيشغل الـ workflow اسمه `hunt`.
- الـ workflow بيدور على وظايف جديدة آخر 24 ساعة، ويبعتلك إيميل بالوظايف المناسبة على إيميلك الأساسي، ومعاها الـ CV المتظبط للوظيفة (PDF و DOCX).
- الـ CVs بتتخزن **مشفرة** في الريبو (`secrets/*.enc`)، ومفتاح فك التشفير موجود بس في GitHub Secrets.
- عشان كده محتاج حاجات كتير: إيميل للبوت، حساب GitHub تاني للبوت، مفاتيح API مجانية، مفتاح تشفير، Secrets، توكن، وcron-job.org.

**الأدوات اللي هتحتاجها على جهازك:** Git، Python 3.12، وPowerShell (على Windows).

---

## 1. إنشاء إيميل جديد للبوت (Gmail)

الإيميل ده هو اللي هيبعت منه البوت الإيميلات. ومن الأفضل يكون إيميل منفصل عن إيميلك الشخصي.

1. افتح `accounts.google.com/signup` واعمل حساب Gmail جديد، مثلاً `<bot-account>@gmail.com`.
2. روح على `myaccount.google.com/security`.
3. دوس على **2-Step Verification** وفعّله (لازم يكون مفعّل عشان تقدر تعمل App Password).
4. افتح `myaccount.google.com/apppasswords`.
5. في خانة **App name** اكتب اسم زي `jobhunter`، ودوس **Create**.
6. هتظهرلك كلمة سر من 16 حرف. **انسخها فورًا واحفظها** في مدير كلمات سر (Password manager). هتحتاجها في الخطوة 5 باسم `GMAIL_APP_PASSWORD`.

> ماتحطش كلمة السر دي في أي ملف من ملفات الريبو، ولا تبعتها لحد.

---

## 2. إنشاء حساب GitHub تاني (Machine account) ورفع الكود

الـ workflow لازم يتشغل من حساب بوت منفصل، وده عشان الريبو يكون **Public** من غير ما يكشف حسابك الشخصي.

### 2.1 إنشاء الحساب
1. افتح `github.com/signup` واسجّل بالإيميل البوت اللي عملته في الخطوة 1.
2. اختار username للبوت (مثلاً `<bot-account>`). اختار اسم مش هيدل على هويتك.
3. فعّل الـ 2FA للحساب ده كمان، واحفظ الـ recovery codes في مدير كلمات السر.

### 2.2 إنشاء ريبو Public
1. من الحساب البوت دوس على **+** في أعلى اليمين، واختار **New repository**.
2. **Repository name:** مثلاً `<repo>` (مثلاً `job-hunter`).
3. اختار **Public**.
4. **ماتختارش** Add a README أو .gitignore أو License، لأن الكود موجود عندك.
5. دوس **Create repository**.

### 2.3 رفع الكود من جهازك
افتح PowerShell في فولدر المشروع (`C:\Users\<your-user>\Projects\CV\job-hunter`) ونفّذ:

```powershell
git init -b main
git add .
git status
git commit -m "Initial commit"
git remote add origin https://github.com/<bot-account>/<repo>.git
git push -u origin main
```

- أمر `git status` قبل الـ commit مهم جدًا: اتأكد إن `private/` و ملفات `.docx` **مش ظاهرين** في القائمة (شرح التأكد في الخطوة 4).
- أول مرة `git push` هيطلب تسجيل دخول. استخدم حساب البوت. لو هيطلب token، اعمل **Personal access token (classic)** من حساب البوت بصلاحية `repo`، أو سجّل دخول من خلال **GitHub Desktop** أو **Git Credential Manager**.

---

## 3. مفاتيح الـ LLM المجانية

المشروع بيستخدم LLM عشان يعمل الـ CV المتظبط (Tailoring). بنستخدم Groq الأول، ولو فشل بنروح لـ Gemini.

### 3.1 Groq
1. افتح `console.groq.com/keys`.
2. سجّل دخول (ممكن بحساب البوت أو حسابك، المهم تحفظ المفتاح).
3. دوس **Create API Key**، واكتب اسم زي `jobhunter`.
4. انسخ المفتاح واحفظه في مدير كلمات السر. هتستخدمه كـ Secret اسمه `GROQ_API_KEY`.

### 3.2 Gemini
1. افتح `aistudio.google.com/apikey`.
2. دوس **Create API key**، واختار مشروع (أو **Create API key in new project**).
3. انسخ المفتاح واحفظه. هيتستخدم كـ Secret اسمه `GEMINI_API_KEY`.

> المفاتيح دي ليها حدود يومية مجانية (quota). لو خلصت، المشروع بيحط الوظيفة في قائمة الانتظار ويبعت الـ CV لاحقًا (شوف جدول المشاكل في الخطوة 11).

---

## 4. تشفير الـ CVs

الـ CVs الأصلية بتتحط في فولدر `private/` وده **مش بيترفع** للريبو (متسجل في `.gitignore`). النسخ المشفرة بس هي اللي بتتعمل commit.

### 4.1 حط الملفات
حط الملفين دول في `private/` بالاسمين دول بالظبط:

- `private/cv_flutter.docx` (CV مسار Flutter / Mobile)
- `private/cv_se.docx` (CV مسار Software Engineering / .NET / Backend)

### 4.2 اعمل مفتاح التشفير
من فولدر المشروع (لازم الـ package يكون متركب، مثلاً بـ `pip install -e .`):

```powershell
python -m jobhunter.crypto keygen
```

الأمر بيطبع سطر طويل واحد. **انسخه واحفظه في مدير كلمات السر** باسم `JH_KEY`.

> **تحذير مهم:** لو ضيّعت المفتاح ده، مش هتقدر تفك تشفير الـ CVs تاني. ولو غيّرته، لازم تعمل التشفير من جديد وتحدّث الـ Secret.

### 4.3 حط المفتاح كـ environment variable (PowerShell)

```powershell
$env:JH_KEY="<الصق-المفتاح-هنا>"
```

> الأمر ده بيشتغل للـ session الحالية بس. لو قفلت PowerShell لازم تحطه تاني.

### 4.4 شفّر الملفات

```powershell
python -m jobhunter.crypto encrypt
```

الأمر بيعمل ملفين:

- `secrets/cv_flutter.docx.enc`
- `secrets/cv_se.docx.enc`

### 4.5 اتأكد إن الملفات الأصلية مش هتترفع

من فولدر الريبو نفّذ:

```powershell
git status
git check-ignore -v private/cv_flutter.docx private/cv_se.docx
```

- الأمر الأول لازم يوريك `secrets/cv_flutter.docx.enc` و `secrets/cv_se.docx.enc` كملفات جديدة، ومايوريش أي حاجة من `private/` ولا أي ملف `.docx`.
- الأمر التاني بيوريك الـ `.gitignore` اللي بيمنع الملفات دي (لازم يطلع سطر فيه `private/` أو `*.docx`).

بعد كده ضيف النسخ المشفرة بس وارفعها:

```powershell
git add secrets/cv_flutter.docx.enc secrets/cv_se.docx.enc
git commit -m "Add encrypted CVs"
git push
```

> لو `git status` وريك أي ملف من `private/` أو `.docx` أصلي، **ماتعملش commit**. اتأكد من `.gitignore` الأول.

---

## 5. الـ GitHub Secrets

### 5.1 إضافة الـ Secrets
1. افتح الريبو على حساب البوت.
2. روح على **Settings** → **Secrets and variables** → **Actions**.
3. دوس **New repository secret** وضيف كل واحد من الستة دول، بنفس الاسم بالظبط:

| Name | القيمة |
|---|---|
| `JH_KEY` | مفتاح التشفير من الخطوة 4.2 |
| `GROQ_API_KEY` | مفتاح Groq من الخطوة 3.1 |
| `GEMINI_API_KEY` | مفتاح Gemini من الخطوة 3.2 |
| `GMAIL_USER` | إيميل البوت، مثلاً `<bot-account>@gmail.com` |
| `GMAIL_APP_PASSWORD` | كلمة سر التطبيق (16 حرف) من الخطوة 1 |
| `MAIL_TO` | `<your-email>+jobhunter@gmail.com` |

> `MAIL_TO` هو إيميلك الشخصي مع `+jobhunter` بعد اسم الإيميل قبل الـ `@`. Gmail بيتعامل معاه زي إيميلك العادي، وده اللي هنستخدمه في الفلتر في الخطوة 8.

### 5.2 صلاحيات الـ workflows
1. روح على **Settings** → **Actions** → **General**.
2. تحت **Workflow permissions** اختار **Read and write permissions**.
3. دوس **Save**.

> ملفات الـ workflows نفسها بتحدد `permissions: contents: write` عشان تكتب `state/`، فالإعداد ده بيتأكد إن الصلاحية مش متقفلة من ناحية الريبو.

---

## 6. Fine-grained Personal Access Token (PAT) للـ cron-job.org

التوكن ده هو اللي cron-job.org هيستخدمه عشان يشغّل الـ workflow. بنعمله بأقل صلاحيات ممكنة.

1. سجّل دخول على حساب البوت، وروح على `github.com/settings/personal-access-tokens`.
2. اختار **Fine-grained tokens** → **Generate new token**.
3. **Token name:** مثلاً `cron-jobhunter`.
4. **Expiration:** اختار مدة (مثلاً 90 يوم). **وحط reminder في الكاليندر** قبل الانتهاء بيومين عشان تجدده.
5. **Resource owner:** حساب البوت.
6. **Repository access:** اختار **Only select repositories**، وحدد **الريبو ده بس**.
7. في **Repository permissions** دوس على **Actions** وخليها **Read and write**.
8. سيب باقي الصلاحيات **No access** (ماتغيّرش حاجة تانية).
9. دوس **Generate token**، وانسخ التوكن (بيبدأ بـ `github_pat_`) واحفظه في مدير كلمات السر.

> التوكن ده مش بيتحط في الريبو أبدًا، بس هتحطه في cron-job.org في الخطوة 7.

---

## 7. إعداد cron-job.org

cron-job.org هو الساعة اللي بتشغّل الـ workflow كل 30 دقيقة.

### 7.1 إنشاء الحساب
1. افتح `cron-job.org/en/` واعمل حساب (استخدم إيميل مش إيميل البوت لو تحب، أو البوت لو عايز).
2. فعّل الإيميل من الرسالة اللي هتوصلك.

### 7.2 إنشاء الـ cronjob
1. من الـ dashboard دوس **Create cronjob**.
2. **Title:** مثلاً `jobhunter`.
3. **URL:** اكتب الرابط ده بالظبط (بدّل `<bot-account>` و `<repo>`):

   ```
   https://api.github.com/repos/<bot-account>/<repo>/actions/workflows/hunt.yml/dispatches
   ```

4. افتح قسم **Advanced**:
   - **Request method:** اختار **POST**.
   - **Headers:** ضيف التلاتة دول كل واحد في سطر:

     ```
     Accept: application/vnd.github+json
     Authorization: Bearer <PAT>
     X-GitHub-Api-Version: 2022-11-28
     ```

     حط مكان `<PAT>` التوكن اللي عملته في الخطوة 6 (من غير ما تكتب كلمة `<PAT>` نفسها).
   - **Request body:** اكتب:

     ```json
     {"ref":"main"}
     ```

5. **Schedule:**
   - اختار **Custom**.
   - **Execution days:** كل الأيام.
   - **Hours:** اختار من **8** لحد **23** (يعني من 8 الصبح لحد 11 بالليل).
   - **Minutes:** اختار **0** و **30** (يعني كل 30 دقيقة).
   - **Timezone:** `Africa/Cairo`.
6. دوس **Create**.

### 7.3 التجربة
1. في صفحة الـ cronjob دوس **Test run** (أو **Execute now** حسب الواجهة).
2. الاستجابة (Response / History) المفروض تبقى **204**. ده معناه إن GitHub استلم الطلب وشغّل الـ workflow.
3. افتح تبويب **Actions** في الريبو وتأكد إن فيه run جديد اسمه `hunt`.

> لو الاستجابة مش 204، شوف جدول المشاكل في الخطوة 11.

> ملحوظة: الـ `Authorization` header بيتخزن في cron-job.org. ماتشاركش صفحة الإعداد مع حد.

---

## 8. فلتر Gmail يحط الوظايف في label

الفلتر ده بيخلي إيميلات الوظايف تتصنف في label اسمه `Job Hunter`، عشان تعرف تفصلها وتعمل لها notification.

1. افتح `mail.google.com` بحسابك الشخصي (اللي فيه `+jobhunter`).
2. دوس على سهم **Show search options** جنب خانة البحث.
3. في خانة **To** اكتب: `+jobhunter`.
4. دوس **Create filter**.
5. فعّل **Apply the label**، واختار **New label**، واكتب اسم `Job Hunter`.
6. (اختياري) فعّل **Skip the Inbox (Archive it)** لو عايز الإيميلات متتخبيش من الـ Inbox وتتشاف في الـ label بس.
7. (اختياري) فعّل **Also apply filter to matching conversations**.
8. دوس **Create filter**.

### 8.1 تفعيل notification للـ label من تطبيق Gmail على الموبايل
1. افتح تطبيق Gmail على موبايلك.
2. دوس على القائمة (☰) → **Settings** → اختار الحساب بتاعك.
3. دوس **Manage labels** (أو **Labels** حسب النسخة) → اختار **Job Hunter**.
4. فعّل **Label notifications** (الاسم ممكن يختلف شوية حسب نسخة التطبيق).

> لو مش لاقي الخيار ده، اتأكد إن الـ notifications للتطبيق مفعّلة من إعدادات الموبايل نفسه.

---

## 9. أول تشغيل

> عشان تجرب من غير ما تستنى الساعة، استخدم `python -m jobhunter.main run --force` (بيشتغل حتى برة 8–24).

1. افتح تبويب **Actions** في الريبو.
2. من الشمال اختار **hunt**.
3. دوس **Run workflow** → اختار الـ branch **main** → **Run workflow**.
4. استنى الـ run يخلص (عادةً بين دقيقة و 5 دقايق بسبب تثبيت LibreOffice).

### 9.1 تابع الـ logs
افتح الـ run، وبص على:

- **Run summary** في الآخر: بيوضح عدد الوظايف اللي اتلقت وكام واحدة اتفلتر وكام إيميل اتبعت.
- خطوة **Decrypt CVs**: لازم تعدي من غير error. لو فشلت، يبقى `JH_KEY` غلط.
- خطوة **Run hunt**: الـ logs بتوضح كل مصدر (LinkedIn، Workable، صفحات الشركات).
- **429 من LinkedIn** أو رسالة `linkedin HTTP 429` عادي ومش مشكلة. LinkedIn بيحظر أحيانًا، والمشروع بيتخطاه وبيكمل الباقي. ماتعملش حاجة، المرة الجاية هتجرب تاني.

### 9.2 الـ state commits
بعد كل run، الـ workflow بيعمل commit لـ `state/` (ملفات `sent.json` و `pending.json`) بالرسالة `state: update [skip ci]`، ده عشان يفتكر الوظايف اللي اتبعتت ومايبعتهاش تاني. لو مفيش تغيير، مفيش commit.

> لو لقيت commits كتير من حساب البوت، ده طبيعي.

---

## 10. التعديل والتخصيص

### 10.1 الشركات (`config/companies_*.yaml`)
الشركات بتتعرّف في ملفات YAML، والملفات المسجلة في `config/settings.yaml` تحت `search.careers.companies_files`. ملف `companies_cairo.yaml` لسه متعملش، والـ loader بيتخطاه لو مش موجود.

كل شركة شكلها كده:

```yaml
companies:
- name: <اسم الشركة>
  city: Alexandria          # Alexandria | Cairo | Giza
  website: https://example.com
  careers_url: https://example.com/careers/
  ats: html                 # html | lever | greenhouse | none ... (شوف PARSERS في src/jobhunter/sources/ats_apis.py)
  ats_slug: null            # مطلوب للـ ATS الـ JSON زي lever و greenhouse
  industry: Software house
  priority: 1               # 1 = أهم حاجة
  notes: ملاحظات حرة
```

- `ats: html` معناه إن المشروع بيقرأ صفحة الـ careers ويقارن التغييرات.
- `ats: lever` أو `greenhouse` معناه إن فيه API رسمي، ولازم `ats_slug` يكون اسم الشركة في الـ ATS.
- `ats: none` معناه إن الشركة بتتخطى من المصدر ده.

### 10.2 الكلمات المفتاحية (`config/settings.yaml`)
```yaml
search:
  keywords:
    - flutter
    - mobile developer
    - software engineer
```

الكلمات دي بتتحط في query واحد (OR) على LinkedIn. زوّد أو شيل حسب اللي بتدور عليه.

### 10.3 المهارات اللي عندك (`config/skills.yaml`)
- `have: true` معناه إنك **فعلًا** بتعرف المهارة دي، وده المصدر اللي الـ LLM بيعتمد عليه في الـ CV.
- `working: true` معناه إن عندك working knowledge بس.
- **حط `have: true` بس للمهارات الحقيقية**. الـ validator بيسمح للـ LLM يضيف بس المهارات اللي `have: true`، فلو حطيت مهارة مش عندك هتتكتب في الـ CV وده خطر عليك في المقابلة.

### 10.4 تحديث الـ CV
1. استبدل `private/cv_flutter.docx` أو `private/cv_se.docx` بالنسخة الجديدة (بنفس الاسم بالظبط).
2. في PowerShell (مع `$env:JH_KEY` متحط):

   ```powershell
   python -m jobhunter.crypto encrypt
   git add secrets/cv_flutter.docx.enc secrets/cv_se.docx.enc
   git commit -m "Update CVs"
   git push
   ```

3. اتأكد من `git status` زي الخطوة 4.5 قبل أي commit.

---

## 11. جدول المشاكل وحلولها

| المشكلة | السبب المحتمل | الحل |
|---|---|---|
| مفيش إيميلات خالص | مفيش وظايف جديدة آخر 24 ساعة، أو الـ run بيفشل | افتح Actions → آخر run → اقرأ الـ logs. اتأكد من GitHub Secrets (`GMAIL_USER`, `GMAIL_APP_PASSWORD`, `MAIL_TO`). اتأكد إن الإيميلات مش في Spam. |
| الإيميلات بتوصل بس مش في الـ label | الفلتر متعملش صح | راجع الخطوة 8، وتأكد إن `+jobhunter` متكتوب بالظبط في خانة To. |
| `429` من LinkedIn | LinkedIn حظر مؤقتًا | عادي، المشروع بيتخطاه. ماتعملش حاجة. |
| `401` في cron-job.org | التوكن (PAT) منتهي أو غلط | اعمل توكن جديد (الخطوة 6)، وحدّث `Authorization` header في cron-job.org. |
| `404` في cron-job.org | الـ URL غلط (اسم البوت أو الريبو أو اسم الـ workflow) | اتأكد إن الـ URL مطابق للخطوة 7.2 بالظبط. |
| `422` في cron-job.org | الـ branch مش `main` أو الـ body غلط | اتأكد إن الـ body هو `{"ref":"main"}`. |
| `Decrypt CVs` بيفشل بـ `InvalidToken` | `JH_KEY` في Secrets مش هو اللي اتعمل بيه التشفير | حدّث الـ Secret `JH_KEY` بالمفتاح الصح، أو اعمل التشفير من جديد بالمفتاح الجديد (الخطوة 4). |
| LLM quota خلصت (Groq و Gemini) | حدود الاستخدام اليومية المجانية | الوظايف بتتحط في `state/pending.json` ويتبعت الـ CV لاحقًا تلقائي. مفيش حاجة تعملها. |
| الـ workflow مش بيشتغل خالص | الـ workflow اتعطل (disabled) من GitHub | روح على Actions وجنب الـ workflow اضغط **Enable workflow**. |
| الـ Actions مفيهوش `hunt` | الكود مش على الـ `main` branch، أو اسم الملف مش `hunt.yml` | اتأكد من الـ push ومن `.github/workflows/hunt.yml`. |
| خطوة `Run hunt` بتفشل بعد ما الـ Decrypt عدى | خطأ في الكود أو secret ناقص | اقرأ الـ error في الـ log، واتأكد إن الـ 6 secrets موجودين بنفس الأسماء. |

---

## 12. تجربة اختيارية: منشورات LinkedIn

فيه فكرة إضافية إن المشروع يدور على **منشورات** LinkedIn (مش الوظايف بس)، عن طريق API بحث مجاني.

- **الحالة الحالية: مقفولة (disabled) افتراضيًا**، وده في `config/settings.yaml`:

  ```yaml
  linkedin_posts:
    enabled: false
  ```

- **الكود مش متنفذ لحد دلوقتي.** مفيش مصدر محدد لسه، ومش هنستخدم أي طريقة بتحاول تتخطى حماية LinkedIn (ولا تسجيل دخول ولا proxies).
- لو قررت تجربها بعدين، هتحتاج تختار API بحث مجاني، وتعمل مصدر جديد في `src/jobhunter/sources/`، وتغير `enabled` لـ `true`. ولازم تفضل تحترم شروط الاستخدام بتاعة المصدر.
