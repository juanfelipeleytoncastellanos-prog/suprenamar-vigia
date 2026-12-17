// ============================================================================
//  VIGÍA IA - Aplicación de escritorio para Windows (SUPRENAMAR)
//
//  Un solo archivo .exe que:
//    1. La primera vez se instala solo en %LOCALAPPDATA%\Programs\VigiaIA,
//       crea íconos en el Escritorio y en el menú Inicio, y aparece en
//       "Aplicaciones instaladas" de Windows (con opción de desinstalar).
//    2. Abre el sistema Vigía en su propia ventana (motor Edge WebView2),
//       sin barra de navegador.
//
//  Se compila con build.ps1 (usa el compilador de C# que ya trae Windows).
//  Argumentos útiles:
//    --url <dirección>   usar otro servidor (pruebas)
//    --sin-instalar      abrir sin instalar (pruebas)
//    /desinstalar        quitar la aplicación del equipo
// ============================================================================
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Reflection;
using System.Runtime.CompilerServices;
using System.Threading.Tasks;
using System.Web.Script.Serialization;
using System.Windows.Forms;
using Microsoft.Win32;
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.WinForms;

[assembly: AssemblyTitle("Vigía IA")]
[assembly: AssemblyDescription("Vigía IA - Seguridad residencial con inteligencia artificial")]
[assembly: AssemblyCompany("SUPRENAMAR Seguridad Privada")]
[assembly: AssemblyProduct("Vigía IA")]
[assembly: AssemblyCopyright("© SUPRENAMAR")]
[assembly: AssemblyVersion("1.1.0.0")]
[assembly: AssemblyFileVersion("1.1.0.0")]

namespace VigiaIA
{
    static class Programa
    {
        public const string VERSION = "1.1.0";
        public const string URL_PRODUCCION = "https://suprenamar-vigia.onrender.com/app";
        public const string NOMBRE = "Vigía IA";

        public static readonly string CarpetaApp = Path.Combine(
            Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "Programs", "VigiaIA");

        public static string CarpetaBin;

        [STAThread]
        static void Main(string[] args)
        {
            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);

            string url = URL_PRODUCCION;
            bool sinInstalar = false;
            for (int i = 0; i < args.Length; i++)
            {
                string a = args[i].ToLowerInvariant();
                if (a == "/desinstalar" || a == "--desinstalar") { Instalador.Desinstalar(); return; }
                if (a == "--sin-instalar") sinInstalar = true;
                if (a == "--url" && i + 1 < args.Length) { url = args[i + 1]; i++; }
            }

            if (!sinInstalar && !Instalador.EstaInstalada())
            {
                Instalador.Instalar();
                return;
            }

            try
            {
                CarpetaBin = sinInstalar
                    ? Path.Combine(Path.GetTempPath(), "VigiaIA-bin")
                    : Path.Combine(CarpetaApp, "bin");
                PrepararComponentes(CarpetaBin);
            }
            catch (Exception ex)
            {
                MessageBox.Show("No se pudieron preparar los componentes de la aplicación.\n\n" + ex.Message,
                    NOMBRE, MessageBoxButtons.OK, MessageBoxIcon.Error);
                return;
            }

            AppDomain.CurrentDomain.AssemblyResolve += delegate (object s, ResolveEventArgs e)
            {
                string archivo = Path.Combine(CarpetaBin, new AssemblyName(e.Name).Name + ".dll");
                return File.Exists(archivo) ? Assembly.LoadFrom(archivo) : null;
            };

            Iniciar(url);
        }

        // Separado en otro método para que los tipos de WebView2 se carguen
        // después de registrar AssemblyResolve.
        [MethodImpl(MethodImplOptions.NoInlining)]
        static void Iniciar(string url)
        {
            Application.Run(new Ventana(url));
        }

        // Extrae las librerías de WebView2 que van incrustadas dentro del .exe.
        static void PrepararComponentes(string carpeta)
        {
            Directory.CreateDirectory(carpeta);
            string[] recursos = { "Microsoft.Web.WebView2.Core.dll", "Microsoft.Web.WebView2.WinForms.dll", "WebView2Loader.dll" };
            Assembly yo = Assembly.GetExecutingAssembly();
            foreach (string nombre in recursos)
            {
                using (Stream origen = yo.GetManifestResourceStream(nombre))
                {
                    if (origen == null) throw new Exception("Falta el componente " + nombre);
                    string destino = Path.Combine(carpeta, nombre);
                    if (File.Exists(destino) && new FileInfo(destino).Length == origen.Length) continue;
                    using (FileStream f = File.Create(destino)) origen.CopyTo(f);
                }
            }
        }

        public static Icon IconoApp()
        {
            try { return Icon.ExtractAssociatedIcon(Application.ExecutablePath); }
            catch { return SystemIcons.Application; }
        }
    }

    // ------------------------------------------------------------------------
    //  Instalación / desinstalación (solo para el usuario actual, sin admin)
    // ------------------------------------------------------------------------
    static class Instalador
    {
        const string CLAVE_DESINSTALAR = @"Software\Microsoft\Windows\CurrentVersion\Uninstall\VigiaIA";

        static string ExeInstalado { get { return Path.Combine(Programa.CarpetaApp, "VigiaIA.exe"); } }
        static string AccesoEscritorio { get { return Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory), "Vigía IA.lnk"); } }
        static string CarpetaMenu { get { return Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.Programs), "Vigía IA"); } }

        public static bool EstaInstalada()
        {
            string actual = Path.GetFullPath(Application.ExecutablePath);
            return string.Equals(actual, Path.GetFullPath(ExeInstalado), StringComparison.OrdinalIgnoreCase);
        }

        public static void Instalar()
        {
            try
            {
                Directory.CreateDirectory(Programa.CarpetaApp);
                try
                {
                    File.Copy(Application.ExecutablePath, ExeInstalado, true);
                }
                catch (IOException)
                {
                    MessageBox.Show("Vigía IA está abierta en este momento.\n\nCiérrela y vuelva a ejecutar el instalador para actualizarla.",
                        Programa.NOMBRE, MessageBoxButtons.OK, MessageBoxIcon.Warning);
                    return;
                }

                CrearAcceso(AccesoEscritorio, ExeInstalado, "", "Abrir Vigía IA");
                Directory.CreateDirectory(CarpetaMenu);
                CrearAcceso(Path.Combine(CarpetaMenu, "Vigía IA.lnk"), ExeInstalado, "", "Abrir Vigía IA");
                CrearAcceso(Path.Combine(CarpetaMenu, "Desinstalar Vigía IA.lnk"), ExeInstalado, "/desinstalar", "Quitar Vigía IA de este equipo");

                using (RegistryKey k = Registry.CurrentUser.CreateSubKey(CLAVE_DESINSTALAR))
                {
                    k.SetValue("DisplayName", "Vigía IA");
                    k.SetValue("DisplayVersion", Programa.VERSION);
                    k.SetValue("Publisher", "SUPRENAMAR Seguridad Privada");
                    k.SetValue("DisplayIcon", ExeInstalado);
                    k.SetValue("InstallLocation", Programa.CarpetaApp);
                    k.SetValue("UninstallString", "\"" + ExeInstalado + "\" /desinstalar");
                    k.SetValue("NoModify", 1, RegistryValueKind.DWord);
                    k.SetValue("NoRepair", 1, RegistryValueKind.DWord);
                    k.SetValue("EstimatedSize", (int)(new FileInfo(ExeInstalado).Length / 1024), RegistryValueKind.DWord);
                }

                MessageBox.Show("Vigía IA se instaló correctamente.\n\nEncontrará el ícono «Vigía IA» en el Escritorio y en el menú Inicio.",
                    Programa.NOMBRE, MessageBoxButtons.OK, MessageBoxIcon.Information);
                Process.Start(ExeInstalado);
            }
            catch (Exception ex)
            {
                MessageBox.Show("No se pudo instalar Vigía IA.\n\n" + ex.Message, Programa.NOMBRE,
                    MessageBoxButtons.OK, MessageBoxIcon.Error);
            }
        }

        public static void Desinstalar()
        {
            DialogResult r = MessageBox.Show("¿Desea quitar Vigía IA de este equipo?", Programa.NOMBRE,
                MessageBoxButtons.YesNo, MessageBoxIcon.Question);
            if (r != DialogResult.Yes) return;
            try
            {
                if (File.Exists(AccesoEscritorio)) File.Delete(AccesoEscritorio);
                if (Directory.Exists(CarpetaMenu)) Directory.Delete(CarpetaMenu, true);
                Registry.CurrentUser.DeleteSubKeyTree(CLAVE_DESINSTALAR, false);

                // El .exe en uso no puede borrarse a sí mismo: se borra la carpeta unos segundos después.
                ProcessStartInfo psi = new ProcessStartInfo("cmd.exe",
                    "/c timeout /t 3 /nobreak >nul & rmdir /s /q \"" + Programa.CarpetaApp + "\"");
                psi.WindowStyle = ProcessWindowStyle.Hidden;
                psi.CreateNoWindow = true;
                Process.Start(psi);

                MessageBox.Show("Vigía IA se quitó de este equipo.", Programa.NOMBRE,
                    MessageBoxButtons.OK, MessageBoxIcon.Information);
            }
            catch (Exception ex)
            {
                MessageBox.Show("No se pudo desinstalar por completo.\n\n" + ex.Message, Programa.NOMBRE,
                    MessageBoxButtons.OK, MessageBoxIcon.Warning);
            }
        }

        static void CrearAcceso(string rutaLnk, string destino, string argumentos, string descripcion)
        {
            Type tipo = Type.GetTypeFromProgID("WScript.Shell");
            object shell = Activator.CreateInstance(tipo);
            object lnk = tipo.InvokeMember("CreateShortcut", BindingFlags.InvokeMethod, null, shell, new object[] { rutaLnk });
            Type t = lnk.GetType();
            t.InvokeMember("TargetPath", BindingFlags.SetProperty, null, lnk, new object[] { destino });
            t.InvokeMember("Arguments", BindingFlags.SetProperty, null, lnk, new object[] { argumentos });
            t.InvokeMember("WorkingDirectory", BindingFlags.SetProperty, null, lnk, new object[] { Path.GetDirectoryName(destino) });
            t.InvokeMember("IconLocation", BindingFlags.SetProperty, null, lnk, new object[] { destino + ",0" });
            t.InvokeMember("Description", BindingFlags.SetProperty, null, lnk, new object[] { descripcion });
            t.InvokeMember("Save", BindingFlags.InvokeMethod, null, lnk, null);
        }
    }

    // ------------------------------------------------------------------------
    //  Ventana principal con el motor WebView2
    // ------------------------------------------------------------------------
    class Ventana : Form
    {
        readonly string urlApp;
        readonly Uri origen;
        readonly WebView2 web;
        bool cargoPantallaInicial;
        CoreWebView2Environment entorno;
        GestorCamaras camaras;
        const string HOST_CAMARAS = "https://camaras.vigia.local/";

        static readonly Color FONDO = Color.FromArgb(6, 11, 20);

        public Ventana(string url)
        {
            urlApp = url;
            origen = new Uri(url);

            Text = "Vigía IA — SUPRENAMAR";
            Icon = Programa.IconoApp();
            BackColor = FONDO;
            StartPosition = FormStartPosition.CenterScreen;
            Size = new Size(1366, 820);
            MinimumSize = new Size(1000, 640);
            WindowState = FormWindowState.Maximized;

            web = new WebView2();
            web.Dock = DockStyle.Fill;
            web.DefaultBackgroundColor = FONDO;
            Controls.Add(web);

            Load += AlCargar;
        }

        async void AlCargar(object sender, EventArgs e)
        {
            try
            {
                CoreWebView2Environment.SetLoaderDllFolderPath(Programa.CarpetaBin);
                string datos = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "VigiaIA", "WebView2");
                entorno = await CoreWebView2Environment.CreateAsync(null, datos, null);
                await web.EnsureCoreWebView2Async(entorno);
                camaras = new GestorCamaras(Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "VigiaIA"));
            }
            catch (WebView2RuntimeNotFoundException)
            {
                DialogResult r = MessageBox.Show(
                    "Este equipo necesita el componente gratuito «Microsoft Edge WebView2» para abrir Vigía IA.\n\n¿Desea abrir la página oficial de Microsoft para instalarlo?",
                    Programa.NOMBRE, MessageBoxButtons.YesNo, MessageBoxIcon.Information);
                if (r == DialogResult.Yes) AbrirEnNavegador("https://go.microsoft.com/fwlink/p/?LinkId=2124703");
                Close();
                return;
            }
            catch (Exception ex)
            {
                MessageBox.Show("No se pudo iniciar Vigía IA.\n\n" + ex.Message, Programa.NOMBRE,
                    MessageBoxButtons.OK, MessageBoxIcon.Error);
                Close();
                return;
            }

            CoreWebView2 core = web.CoreWebView2;
            core.Settings.UserAgent = core.Settings.UserAgent + " VigiaIA-App/" + Programa.VERSION;
            core.Settings.AreDevToolsEnabled = false;
            core.Settings.IsStatusBarEnabled = false;
            core.Settings.AreBrowserAcceleratorKeysEnabled = true;
            core.Settings.IsGeneralAutofillEnabled = false;
            core.Settings.IsPasswordAutosaveEnabled = false;

            core.DocumentTitleChanged += delegate { Text = string.IsNullOrEmpty(core.DocumentTitle) || core.DocumentTitle.StartsWith("data:") ? "Vigía IA — SUPRENAMAR" : core.DocumentTitle; };
            core.PermissionRequested += AlPedirPermiso;
            core.NewWindowRequested += AlPedirVentanaNueva;
            core.NavigationStarting += AlIniciarNavegacion;
            core.NavigationCompleted += AlTerminarNavegacion;
            core.WebMessageReceived += AlRecibirMensaje;
            core.AddWebResourceRequestedFilter(HOST_CAMARAS + "*", CoreWebView2WebResourceContext.All);
            core.WebResourceRequested += AlPedirImagenCamara;

            core.NavigateToString(PaginaCargando());
        }

        // ---------------- Cámaras: mensajes desde el panel ----------------
        void AlRecibirMensaje(object sender, CoreWebView2WebMessageReceivedEventArgs e)
        {
            if (!EsDelSistema(e.Source)) return;
            Dictionary<string, object> msg;
            try { msg = new JavaScriptSerializer().Deserialize<Dictionary<string, object>>(e.WebMessageAsJson); }
            catch { return; }
            if (msg == null) return;

            object v;
            string accion = msg.TryGetValue("accion", out v) ? Convert.ToString(v) : "";
            string idPeticion = msg.TryGetValue("peticion", out v) ? Convert.ToString(v) : "";
            Dictionary<string, object> datos = msg.TryGetValue("camara", out v) ? v as Dictionary<string, object> : null;

            if (accion == "listar")
            {
                Responder(idPeticion, true, null, camaras.ListaPublica());
            }
            else if (accion == "guardar")
            {
                string error;
                CamaraConfig c = camaras.Construir(datos, out error);
                if (c == null) { Responder(idPeticion, false, error, null); return; }
                camaras.Agregar(c);
                Responder(idPeticion, true, "Cámara guardada en este equipo.", camaras.ListaPublica());
            }
            else if (accion == "eliminar")
            {
                string id = msg.TryGetValue("id", out v) ? Convert.ToString(v) : "";
                camaras.Eliminar(id);
                Responder(idPeticion, true, "Cámara eliminada de este equipo.", camaras.ListaPublica());
            }
            else if (accion == "probar")
            {
                string error;
                CamaraConfig c = camaras.Construir(datos, out error);
                if (c == null) { Responder(idPeticion, false, error, null); return; }
                Task.Run(() =>
                {
                    string err;
                    byte[] img = camaras.Imagen(c, 1, out err);
                    string texto = img != null ? "Conexión exitosa: la cámara envió imagen (" + (img.Length / 1024) + " KB)." : err;
                    BeginInvoke((Action)(() => Responder(idPeticion, img != null, texto, null)));
                });
            }
        }

        void Responder(string idPeticion, bool ok, string mensaje, object datos)
        {
            Dictionary<string, object> r = new Dictionary<string, object>();
            r["tipo"] = "camaras";
            r["peticion"] = idPeticion;
            r["ok"] = ok;
            r["mensaje"] = mensaje;
            r["camaras"] = datos;
            try { web.CoreWebView2.PostWebMessageAsJson(new JavaScriptSerializer().Serialize(r)); } catch { }
        }

        // ---------------- Cámaras: imágenes en vivo ----------------
        // El panel pide https://camaras.vigia.local/imagen/{id}/{canal} y la app
        // la trae de la cámara por la red local. Nunca sale a internet.
        void AlPedirImagenCamara(object sender, CoreWebView2WebResourceRequestedEventArgs e)
        {
            Uri u;
            if (!Uri.TryCreate(e.Request.Uri, UriKind.Absolute, out u) || !EsDelSistema(web.CoreWebView2.Source))
            {
                e.Response = entorno.CreateWebResourceResponse(null, 403, "Forbidden", "");
                return;
            }
            string[] partes = u.AbsolutePath.Trim('/').Split('/');
            int canal;
            if (partes.Length != 3 || partes[0] != "imagen" || !int.TryParse(partes[2], out canal))
            {
                e.Response = entorno.CreateWebResourceResponse(null, 404, "Not Found", "");
                return;
            }
            CamaraConfig c = camaras.Buscar(partes[1]);
            CoreWebView2Deferral espera = e.GetDeferral();
            Task.Run(() =>
            {
                string error;
                byte[] img = camaras.Imagen(c, canal, out error);
                BeginInvoke((Action)(() =>
                {
                    try
                    {
                        if (img != null)
                            e.Response = entorno.CreateWebResourceResponse(new MemoryStream(img), 200, "OK",
                                "Content-Type: image/jpeg\r\nCache-Control: no-store\r\nAccess-Control-Allow-Origin: *");
                        else
                            e.Response = entorno.CreateWebResourceResponse(null, 502, "Bad Gateway",
                                "Cache-Control: no-store\r\nAccess-Control-Allow-Origin: *");
                    }
                    catch { }
                    finally { espera.Complete(); }
                }));
            });
        }

        bool EsDelSistema(string url)
        {
            Uri u;
            if (!Uri.TryCreate(url, UriKind.Absolute, out u)) return false;
            return u.Scheme == origen.Scheme && u.Host == origen.Host && u.Port == origen.Port;
        }

        // Cámara para la captura biométrica: se permite solo al sistema Vigía.
        void AlPedirPermiso(object sender, CoreWebView2PermissionRequestedEventArgs e)
        {
            if (EsDelSistema(e.Uri) && e.PermissionKind == CoreWebView2PermissionKind.Camera)
                e.State = CoreWebView2PermissionState.Allow;
            else if (!EsDelSistema(e.Uri))
                e.State = CoreWebView2PermissionState.Deny;
        }

        // Enlaces que abren ventana nueva (por ejemplo, el portal de residentes) van al navegador.
        void AlPedirVentanaNueva(object sender, CoreWebView2NewWindowRequestedEventArgs e)
        {
            e.Handled = true;
            AbrirEnNavegador(e.Uri);
        }

        void AlIniciarNavegacion(object sender, CoreWebView2NavigationStartingEventArgs e)
        {
            string u = e.Uri ?? "";
            if (u.StartsWith("data:") || u.StartsWith("about:")) return;
            if (!EsDelSistema(u))
            {
                e.Cancel = true;
                AbrirEnNavegador(u);
            }
        }

        void AlTerminarNavegacion(object sender, CoreWebView2NavigationCompletedEventArgs e)
        {
            CoreWebView2 core = web.CoreWebView2;
            if (!cargoPantallaInicial)
            {
                cargoPantallaInicial = true;
                core.Navigate(urlApp);
                return;
            }
            if (!e.IsSuccess && EsDelSistema(core.Source))
            {
                core.NavigateToString(PaginaSinConexion());
            }
        }

        static void AbrirEnNavegador(string url)
        {
            try
            {
                if (url.StartsWith("http://") || url.StartsWith("https://")) Process.Start(url);
            }
            catch { }
        }

        static string Estilos()
        {
            return "<style>html,body{margin:0;height:100%;background:#060b14;color:#e8eef8;font-family:'Segoe UI',sans-serif}" +
                   "body{display:flex;align-items:center;justify-content:center;text-align:center}" +
                   ".c{max-width:460px;padding:30px}.s{width:46px;height:46px;margin:0 auto 22px;border:4px solid rgba(59,167,255,.2);border-top-color:#3ba7ff;border-radius:50%;animation:g 1s linear infinite}" +
                   "@keyframes g{to{transform:rotate(360deg)}}h1{font-size:22px;margin:0 0 8px}h1 span{color:#f2c14e}p{color:#8597b2;margin:0 0 6px;font-size:14px}" +
                   "button{margin-top:18px;padding:11px 22px;border-radius:10px;border:1px solid #4fb2ff;background:linear-gradient(180deg,#3ba7ff,#1f7fd6);color:#fff;font:600 14px 'Segoe UI';cursor:pointer}</style>";
        }

        static string PaginaCargando()
        {
            return "<!DOCTYPE html><html lang='es'><head><meta charset='utf-8'><title>Vigía IA</title>" + Estilos() + "</head><body><div class='c'>" +
                   "<div class='s'></div><h1>SUPRENAMAR <span>VIGÍA IA</span></h1>" +
                   "<p>Conectando con el centro de control…</p><p>La primera conexión del día puede tardar hasta un minuto.</p></div></body></html>";
        }

        string PaginaSinConexion()
        {
            string u = urlApp.Replace("'", "%27");
            return "<!DOCTYPE html><html lang='es'><head><meta charset='utf-8'><title>Vigía IA - Sin conexión</title>" + Estilos() + "</head><body><div class='c'>" +
                   "<h1>No hay conexión con el servidor</h1>" +
                   "<p>Verifique la conexión a internet de este equipo.</p><p id='t'>Reintentando en 10 segundos…</p>" +
                   "<button onclick=\"location.href='" + u + "'\">Reintentar ahora</button>" +
                   "<script>var n=10;setInterval(function(){n--;if(n<=0){location.href='" + u + "';}else{document.getElementById('t').textContent='Reintentando en '+n+' segundos…';}},1000);</script>" +
                   "</div></body></html>";
        }
    }
}
