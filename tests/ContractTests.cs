// Compile with revit2024/Contract.cs and System.Xml.Linq. No Revit dependencies.
// Run with no arguments for regression tests or with a .r24 file and a catalog CSV.
using RobotBarras;
using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Threading;
using System.Xml;

internal static class ContractTests
{
    static void Check(bool ok, string message)
    {
        if (!ok) throw new InvalidOperationException(message);
    }

    static void Matching()
    {
        var p = new Profile { Name="Série 1", Shape="W", H=200, B=90, Tw=4, Tf=6, Role="beam" };
        var beam = new Item { Family="Acme-A", Name="X", Shape="W", H=200, B=90, Tw=4, Tf=6 };
        var column = new Item { Family="Acme-B", Name="Y", Column=true, Shape="W", H=200, B=90, Tw=4, Tf=6 };
        var other = new Item { Family="Other", Name="Z", Shape="W", H=200, B=90, Tw=4, Tf=6 };
        var sameName = new Item { Family="Acme-C", Name=p.Name, Shape="W", H=200, B=90, Tw=5, Tf=6 };
        var catalog = new[] { column, sameName, other, beam };
        var options = p.Choices(catalog, "  ACME- ");
        Check(options.Count == 2 && options[0] == beam, "Family filter and beam category");
        Check(p.Suggest(options) == beam, "Different name, same geometry");
        Check(p.Suggest(p.Choices(catalog, "")) == null, "Ambiguous matches");
        Check(p.Suggest(p.Choices(new[] { sameName }, "")) == null, "Same name, different section");
        Check(p.Suggest(p.Choices(catalog, "missing")) == null, "Missing family");
        p.Role = "column";
        Check(p.Suggest(p.Choices(catalog, "Acme-")) == column, "Prefer native column");
        Check(p.Suggest(p.Choices(new[] { beam }, "")) == beam, "Vertical framing fallback");
        p.Role = "brace";
        Check(p.Suggest(p.Choices(catalog, "Acme-")) == beam, "Brace category");
        p.Warning = "Review";
        Check(p.Suggest(p.Choices(catalog, "Acme-")) == null, "Warning requires approval");
        p.Warning = "";
        beam.Shape = "U";
        Check(!p.Matches(beam), "Different shapes");
        p.Shape = "U";
        beam.H += 0.5; beam.Tw += 0.15;
        Check(p.Matches(beam), "Boundary differences");
        beam.Tw += 0.01;
        Check(!p.Matches(beam), "Web beyond tolerance");
        beam.Tw = p.Tw; beam.B += 0.51;
        Check(!p.Matches(beam), "Width beyond tolerance");
        beam.B = p.B; p.Shape = beam.Shape = "?";
        Check(!p.Matches(beam), "Unknown shape");
        p.Shape = beam.Shape = "L";
        Check(p.Matches(beam), "Angle section");
        p.Tf = beam.Tf = 0;
        Check(!p.Matches(beam), "Zero thickness");
    }

    static void Reject(string path, string xml, string label)
    {
        File.WriteAllText(path, xml);
        try { Package.Read(path); }
        catch (InvalidDataException) { return; }
        catch (XmlException) { return; }
        throw new InvalidOperationException("Package accepted: " + label);
    }

    static void Parsing()
    {
        const string profile = "<Profile id='p1' name='S1' role='beam' shape='W' warning='' count='1' h='200' b='90' tw='4' tf='6'/>";
        const string bar = "<Bar id='17' n1='2' n2='4' profile='p1' x1='0' y1='0' z1='2.5' x2='3000' y2='4000' z2='2.5' material='M' gamma='-0.125'/>";
        string xml = "<RobotRevit version='1' units='mm' source='" + new string('a', 64) +
            "' title='A &amp; B' prefix='Acme'><Profiles>" + profile + "</Profiles><Bars>" + bar + "</Bars></RobotRevit>";
        var path = Path.GetTempFileName();
        try
        {
            File.WriteAllText(path, xml);
            var p = Package.Read(path);
            var b = p.Bars.Single();
            Check(p.Profiles.Single() == b.Profile && b.Number == 17 && b.Length == 5000 &&
                  b.Gamma == -0.125 && b.Z1 == 2.5 && p.Title == "A & B", "Round-trip fields");
            Reject(path, xml.Replace("mm", "ft"), "wrong units");
            Reject(path, xml.Replace("version='1'", "version='2'"), "wrong version");
            Reject(path, xml.Replace("count='1'", "count='2'"), "wrong count");
            Reject(path, xml.Replace("beam", "other"), "wrong role");
            Reject(path, xml.Replace("profile='p1'", "profile='p2'"), "unknown profile");
            Reject(path, xml.Replace("tw='4'", "tw='-4'"), "negative dimension");
            Reject(path, xml.Replace("3000", "NaN"), "non-finite coordinate");
            Reject(path, xml.Replace("n1='2'", "n1='4'"), "same node");
            Reject(path, xml.Replace("3000", "0").Replace("4000", "0"), "zero length");
            Reject(path, xml.Replace(profile, profile + profile), "duplicate profile");
            Reject(path, xml.Replace(bar, bar + bar).Replace("count='1'", "count='2'"), "duplicate bar");
            Reject(path, "<!DOCTYPE RobotRevit>" + xml, "DTD");
        }
        finally { File.Delete(path); }
    }

    static double Mm(string text)
    {
        return double.Parse(text, NumberStyles.Float, CultureInfo.InvariantCulture);
    }

    static void Report(string path, string csv)
    {
        var p = Package.Read(path);
        var catalog = new List<Item>();
        using (var reader = File.OpenText(csv))
        {
            Check(reader.ReadLine() == "family;type;category;shape;h;b;tw;tf", "Catalog header");
            string line;
            while ((line = reader.ReadLine()) != null)
            {
                var row = line.Split(';');
                Check(row.Length == 8 && (row[2] == "framing" || row[2] == "column"), "Catalog record");
                catalog.Add(new Item { Id=catalog.Count+1, Family=row[0], Name=row[1],
                    Column=row[2]=="column", Shape=row[3], H=Mm(row[4]), B=Mm(row[5]), Tw=Mm(row[6]), Tf=Mm(row[7]) });
            }
        }
        Console.WriteLine("Tipos no catálogo: {0}. Grupos de barras: {1}.", catalog.Count, p.Profiles.Count);
        int matched = 0;
        foreach (var profile in p.Profiles)
        {
            var item = profile.Suggest(profile.Choices(catalog, p.Prefix));
            if (item != null) matched += profile.Count;
            Console.WriteLine("{0} | {1} | {2} | {3} | {4}", profile.Name, profile.RolePt,
                profile.Count, profile.Dimensions, item == null ? "Revisar. " + profile.Warning : item.ToString());
        }
        Console.WriteLine("Total de barras: {0}. Com sugestão: {1}. Para revisão: {2}.",
            p.Bars.Count, matched, p.Bars.Count - matched);
    }

    public static int Main(string[] args)
    {
        Thread.CurrentThread.CurrentCulture = CultureInfo.GetCultureInfo("pt-BR");
        Matching();
        Parsing();
        Console.WriteLine("OK. Testes de leitura e correspondência.");
        if (args.Length == 2) Report(args[0], args[1]);
        else if (args.Length != 0) throw new ArgumentException("Usage: ContractTests [model.r24 catalog.csv]");
        return 0;
    }
}
