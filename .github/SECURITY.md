# Política de seguridad / Security Policy

<p>
  <a href="#-español">🇪🇸 Español</a> · <a href="#-english">🇬🇧 English</a>
</p>

<a id="-español"></a>
## 🇪🇸 Español

### Versiones con soporte
Solo reciben correcciones las versiones más recientes:

| Versión | Soporte |
| ------- | ------- |
| `1.1.x` | ✅ Sí |
| `< 1.1.0` | ❌ No |

### Cómo reportar un fallo de seguridad
Si encuentras un problema grave de seguridad (por ejemplo, ejecución inesperada de código al leer un CSV manipulado o una vulnerabilidad crítica en alguna librería incluida), **no abras un Issue público**.

Usa el botón **Report a vulnerability** en la pestaña de seguridad de este repositorio para avisarme en privado, indicando:
* Versión de HIMF (`HIMF.exe` o código fuente Python).
* Qué ocurre y cómo reproducirlo.
* Un CSV de ejemplo sin datos personales, si el fallo ocurre al cargar un archivo.

> HIMF es un proyecto gratuito hecho en mi tiempo libre. Revisaré los avisos y responderé en cuanto pueda.

---

<a id="-english"></a>
## 🇬🇧 English

### Supported versions
Only the latest release receives fixes:

| Version | Supported |
| ------- | --------- |
| `1.1.x` | ✅ Yes |
| `< 1.1.0` | ❌ No |

### Reporting a security vulnerability
If you find a serious security issue (for example, unexpected code execution when parsing a crafted CSV or a critical vulnerability in a bundled dependency), **please do not open a public Issue**.

Use the **Report a vulnerability** button in this repository's security tab to send a private report, including:
* HIMF version (`HIMF.exe` or Python source).
* What happens and steps to reproduce it.
* A sample CSV stripped of personal data, if triggered by loading a file.

> HIMF is a free hobby project maintained in my spare time. I'll review reports and respond as soon as I can.
