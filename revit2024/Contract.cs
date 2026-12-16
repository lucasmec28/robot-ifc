using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Text.RegularExpressions;
using System.Xml;
using System.Xml.Linq;

namespace RobotBarras
{
    // Shared with the standalone compatibility check. Dimensions are always millimetres.
    public class Section
    {
        public string Shape;
        public double H, B, Tw, Tf;
        public string Dimensions {
            get { return string.Format(CultureInfo.InvariantCulture,
                "{0}  {1:0.###} × {2:0.###} / {3:0.###} / {4:0.###}", Shape, H, B, Tw, Tf); }
        }
        public bool Matches(Section x)
        {
            return Shape == x.Shape && (Shape == "W" || Shape == "L" || Shape == "U")
                && H > 0 && B > 0 && Tw > 0 && Tf > 0 && x.H > 0 && x.B > 0 && x.Tw > 0 && x.Tf > 0
                && Math.Abs(H-x.H) <= 0.50001 && Math.Abs(B-x.B) <= 0.50001
                && Math.Abs(Tw-x.Tw) <= 0.15001 && Math.Abs(Tf-x.Tf) <= 0.15001;
        }
    }

    public class Item : Section
    {
        public string Family, Name;
        public bool Column;
        public long Id;
        public override string ToString()
        {
            return Family + "  •  " + Name + (Column ? "  [pilar]" : "  [estrutura]");
        }
    }

    public class Profile : Section
    {
        public string Id, Name, Role, Warning;
        public int Count;
        public string RolePt {
            get { return Role == "column" ? "Pilar" : Role == "brace" ? "Contrav." : "Viga"; }
        }

        public List<Item> Choices(IEnumerable<Item> catalog, string prefix)
        {
            // Names only order choices. A name can never override a dimension mismatch.
            return catalog.Where(t => (Role == "column" || !t.Column) &&
                    t.Family.StartsWith(prefix.Trim(), StringComparison.OrdinalIgnoreCase))
                .OrderByDescending(t => Matches(t)).ThenByDescending(t => t.Column)
                .ThenByDescending(t => Shape == t.Shape)
                .ThenBy(t => Math.Abs(t.H-H) + Math.Abs(t.B-B) + Math.Abs(t.Tw-Tw) + Math.Abs(t.Tf-Tf))
                .ThenBy(t => t.Family).ThenBy(t => t.Name).ToList();
        }

        public Item Suggest(List<Item> choices)
        {
            if (!string.IsNullOrWhiteSpace(Warning)) return null;
            var valid = choices.Where(t => Matches(t)).ToList();
            if (Role == "column" && valid.Any(t => t.Column))
                valid = valid.Where(t => t.Column).ToList();
            return valid.Count == 1 ? valid[0] : null;
        }
    }

    public class Bar
    {
        public int Number, N1, N2;
        public Profile Profile;
        public double X1, Y1, Z1, X2, Y2, Z2, Gamma;
        public string Material;
        public double Length {
            get { return Math.Sqrt(Math.Pow(X1-X2,2) + Math.Pow(Y1-Y2,2) + Math.Pow(Z1-Z2,2)); }
        }
    }

    public class Package
    {
        public string Source, Title, Prefix;
        public List<Bar> Bars = new List<Bar>();
        public List<Profile> Profiles = new List<Profile>();

        static string Text(XElement x, string key)
        {
            var s = (string)x.Attribute(key);
            if (s == null || s.Length > 500) throw new InvalidDataException("Campo inválido: " + key);
            return s.Trim();
        }
        static double Num(XElement x, string key, double limit)
        {
            double value;
            if (!double.TryParse(Text(x,key), NumberStyles.Float, CultureInfo.InvariantCulture, out value)
                || double.IsNaN(value) || Math.Abs(value) > limit)
                throw new InvalidDataException("Número inválido: " + key);
            return value;
        }
        static int Id(XElement x, string key)
        {
            int n;
            if (!int.TryParse(Text(x,key), NumberStyles.None, CultureInfo.InvariantCulture, out n) || n < 1)
                throw new InvalidDataException("Identificador inválido: " + key);
            return n;
        }

        public static Package Read(string path)
        {
            var settings = new XmlReaderSettings { DtdProcessing = DtdProcessing.Prohibit, XmlResolver = null,
                MaxCharactersInDocument = 32000000 };
            XElement root;
            using (var stream = File.OpenRead(path))
            using (var reader = XmlReader.Create(stream, settings))
                root = XElement.Load(reader);
            if (root.Name != "RobotRevit" || Text(root,"version") != "1" || Text(root,"units") != "mm"
                || root.Elements("Profiles").Count() != 1 || root.Elements("Bars").Count() != 1)
                throw new InvalidDataException("Use um arquivo .r24 em milímetros gerado pelo Robot IFC.");
            var p = new Package { Source=Text(root,"source"), Title=Text(root,"title"), Prefix=Text(root,"prefix") };
            if (!Regex.IsMatch(p.Source, "^[0-9a-f]{64}$"))
                throw new InvalidDataException("Identificação do modelo inválida.");
            var byId = new Dictionary<string,Profile>();
            foreach (var x in root.Element("Profiles").Elements())
            {
                var v = new Profile { Id=Text(x,"id"), Name=Text(x,"name"), Role=Text(x,"role"),
                    Shape=Text(x,"shape"), Warning=Text(x,"warning"), Count=Id(x,"count"),
                    H=Num(x,"h",100000), B=Num(x,"b",100000), Tw=Num(x,"tw",100000), Tf=Num(x,"tf",100000) };
                if (x.Name != "Profile" || v.Id == "" || byId.ContainsKey(v.Id)
                    || !new[]{"beam","column","brace"}.Contains(v.Role)
                    || Math.Min(Math.Min(v.H,v.B),Math.Min(v.Tw,v.Tf)) < 0)
                    throw new InvalidDataException("Perfil inválido ou repetido: " + v.Name);
                byId.Add(v.Id,v);
                p.Profiles.Add(v);
            }
            var ids = new HashSet<int>();
            foreach (var x in root.Element("Bars").Elements())
            {
                var b = new Bar { Number=Id(x,"id"), N1=Id(x,"n1"), N2=Id(x,"n2"),
                    Material=Text(x,"material"), Gamma=Num(x,"gamma",1000),
                    X1=Num(x,"x1",16000000), Y1=Num(x,"y1",16000000), Z1=Num(x,"z1",16000000),
                    X2=Num(x,"x2",16000000), Y2=Num(x,"y2",16000000), Z2=Num(x,"z2",16000000) };
                if (x.Name != "Bar" || !ids.Add(b.Number) || b.N1 == b.N2 || b.Length < 0.01 ||
                    !byId.TryGetValue(Text(x,"profile"),out b.Profile))
                    throw new InvalidDataException("Barra repetida, degenerada ou sem perfil: " + b.Number);
                p.Bars.Add(b);
            }
            var counts = p.Bars.GroupBy(b => b.Profile).ToDictionary(g => g.Key,g => g.Count());
            if (ids.Count == 0 || p.Profiles.Any(v => !counts.ContainsKey(v) || counts[v] != v.Count))
                throw new InvalidDataException("Quantidade de barras inconsistente.");
            return p;
        }
    }
}
