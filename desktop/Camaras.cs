// ============================================================================
//  VIGÍA IA - Cámaras Dahua en la red local
//
//  La configuración (IP, usuario y contraseña) se guarda SOLO en este PC,
//  en %LOCALAPPDATA%\VigiaIA\camaras.json. La contraseña va cifrada con la
//  protección de datos de Windows (solo este usuario de Windows la descifra).
//  Nada de esto se envía al servidor de Vigía en internet.
//
//  Imagen en vivo: http://IP:PUERTO/cgi-bin/snapshot.cgi?channel=N
//  (API HTTP estándar de Dahua, autenticación Digest).
// ============================================================================
using System;
using System.Collections.Generic;
using System.IO;
using System.Net;
using System.Security.Cryptography;
using System.Text;
using System.Web.Script.Serialization;

namespace VigiaIA
{
    public class CamaraConfig
    {
        public string Id { get; set; }
        public string Nombre { get; set; }
        public string Ip { get; set; }
        public int Puerto { get; set; }
        public string Usuario { get; set; }
        public string ClaveCifrada { get; set; }
        public int Canales { get; set; }
    }

    public class GestorCamaras
    {
        static readonly byte[] ENTROPIA = Encoding.UTF8.GetBytes("SUPRENAMAR-VigiaIA-camaras-v1");
        readonly string archivo;
        readonly object candado = new object();
        List<CamaraConfig> camaras = new List<CamaraConfig>();

        public GestorCamaras(string carpetaDatos)
        {
            Directory.CreateDirectory(carpetaDatos);
            archivo = Path.Combine(carpetaDatos, "camaras.json");
            ServicePointManager.DefaultConnectionLimit = Math.Max(ServicePointManager.DefaultConnectionLimit, 6);
            Cargar();
        }

        void Cargar()
        {
            try
            {
                if (File.Exists(archivo))
                {
                    List<CamaraConfig> l = new JavaScriptSerializer().Deserialize<List<CamaraConfig>>(File.ReadAllText(archivo, Encoding.UTF8));
                    if (l != null) camaras = l;
                }
            }
            catch { camaras = new List<CamaraConfig>(); }
        }

        void Guardar()
        {
            string temporal = archivo + ".tmp";
            File.WriteAllText(temporal, new JavaScriptSerializer().Serialize(camaras), Encoding.UTF8);
            if (File.Exists(archivo)) File.Delete(archivo);
            File.Move(temporal, archivo);
        }

        // Lista para la pantalla: nunca incluye contraseñas.
        public List<Dictionary<string, object>> ListaPublica()
        {
            lock (candado)
            {
                List<Dictionary<string, object>> r = new List<Dictionary<string, object>>();
                foreach (CamaraConfig c in camaras)
                {
                    Dictionary<string, object> d = new Dictionary<string, object>();
                    d["id"] = c.Id; d["nombre"] = c.Nombre; d["ip"] = c.Ip; d["puerto"] = c.Puerto;
                    d["usuario"] = c.Usuario; d["canales"] = c.Canales;
                    r.Add(d);
                }
                return r;
            }
        }

        public CamaraConfig Buscar(string id)
        {
            lock (candado)
            {
                foreach (CamaraConfig c in camaras) if (c.Id == id) return c;
                return null;
            }
        }

        // Valida y arma una configuración a partir de lo que envía la pantalla.
        // Si clave viene vacía y la cámara ya existía, conserva la clave anterior.
        public CamaraConfig Construir(Dictionary<string, object> datos, out string error)
        {
            error = null;
            string id = Texto(datos, "id");
            string nombre = Texto(datos, "nombre");
            string ip = Texto(datos, "ip");
            string usuario = Texto(datos, "usuario");
            string clave = Texto(datos, "clave");
            int puerto = Numero(datos, "puerto", 80);
            int canales = Numero(datos, "canales", 1);

            if (nombre.Length == 0) { error = "Escriba un nombre para la cámara o grabador."; return null; }
            if (ip.Length == 0 || ip.Contains("/") || ip.Contains(" ") || ip.Contains("@")) { error = "Escriba una dirección IP válida, por ejemplo 192.168.1.108."; return null; }
            if (puerto < 1 || puerto > 65535) { error = "El puerto debe estar entre 1 y 65535 (normalmente 80)."; return null; }
            if (canales < 1 || canales > 64) { error = "El número de canales debe estar entre 1 y 64."; return null; }
            if (usuario.Length == 0) { error = "Escriba el usuario de la cámara (normalmente admin)."; return null; }

            CamaraConfig anterior = string.IsNullOrEmpty(id) ? null : Buscar(id);
            string cifrada;
            if (clave.Length > 0) cifrada = Cifrar(clave);
            else if (anterior != null) cifrada = anterior.ClaveCifrada;
            else { error = "Escriba la contraseña de la cámara."; return null; }

            CamaraConfig c = new CamaraConfig();
            c.Id = anterior != null ? anterior.Id : Guid.NewGuid().ToString("N").Substring(0, 12);
            c.Nombre = nombre; c.Ip = ip; c.Puerto = puerto; c.Usuario = usuario; c.ClaveCifrada = cifrada; c.Canales = canales;
            return c;
        }

        public void Agregar(CamaraConfig c)
        {
            lock (candado)
            {
                int i = camaras.FindIndex(x => x.Id == c.Id);
                if (i >= 0) camaras[i] = c; else camaras.Add(c);
                Guardar();
            }
        }

        public void Eliminar(string id)
        {
            lock (candado)
            {
                camaras.RemoveAll(x => x.Id == id);
                Guardar();
            }
        }

        // Pide una imagen JPEG al equipo Dahua. Devuelve null y un mensaje si falla.
        public byte[] Imagen(CamaraConfig c, int canal, out string error)
        {
            error = null;
            if (c == null) { error = "Cámara no encontrada."; return null; }
            if (canal < 1 || canal > c.Canales) { error = "Canal fuera de rango."; return null; }
            try
            {
                Uri uri = new Uri("http://" + c.Ip + ":" + c.Puerto + "/cgi-bin/snapshot.cgi?channel=" + canal);
                NetworkCredential cred = new NetworkCredential(c.Usuario, Descifrar(c.ClaveCifrada));
                CredentialCache cache = new CredentialCache();
                cache.Add(uri, "Digest", cred);
                cache.Add(uri, "Basic", cred);

                HttpWebRequest req = (HttpWebRequest)WebRequest.Create(uri);
                req.Credentials = cache;
                req.Timeout = 6000;
                req.ReadWriteTimeout = 6000;
                req.KeepAlive = true;
                req.UserAgent = "VigiaIA/1.1";
                req.Proxy = null;

                using (HttpWebResponse resp = (HttpWebResponse)req.GetResponse())
                using (Stream s = resp.GetResponseStream())
                using (MemoryStream ms = new MemoryStream())
                {
                    s.CopyTo(ms);
                    byte[] datos = ms.ToArray();
                    if (datos.Length < 4 || datos[0] != 0xFF || datos[1] != 0xD8)
                    {
                        error = "El equipo respondió, pero no envió una imagen.";
                        return null;
                    }
                    return datos;
                }
            }
            catch (WebException ex)
            {
                HttpWebResponse r = ex.Response as HttpWebResponse;
                if (r != null && r.StatusCode == HttpStatusCode.Unauthorized) error = "Usuario o contraseña de la cámara incorrectos.";
                else if (r != null) error = "La cámara respondió con error " + (int)r.StatusCode + ". Revise el número de canal.";
                else if (ex.Status == WebExceptionStatus.Timeout) error = "La cámara no responde (tiempo agotado). Revise la IP y que el PC esté en la misma red.";
                else error = "No se pudo conectar con " + c.Ip + ". Revise la IP, el puerto y la red.";
                return null;
            }
            catch (Exception ex)
            {
                error = "Error al conectar: " + ex.Message;
                return null;
            }
        }

        static string Cifrar(string texto)
        {
            byte[] b = ProtectedData.Protect(Encoding.UTF8.GetBytes(texto), ENTROPIA, DataProtectionScope.CurrentUser);
            return Convert.ToBase64String(b);
        }

        static string Descifrar(string base64)
        {
            byte[] b = ProtectedData.Unprotect(Convert.FromBase64String(base64 ?? ""), ENTROPIA, DataProtectionScope.CurrentUser);
            return Encoding.UTF8.GetString(b);
        }

        static string Texto(Dictionary<string, object> d, string k)
        {
            object v;
            return d != null && d.TryGetValue(k, out v) && v != null ? Convert.ToString(v).Trim() : "";
        }

        static int Numero(Dictionary<string, object> d, string k, int defecto)
        {
            int n;
            return int.TryParse(Texto(d, k), out n) ? n : defecto;
        }
    }
}
