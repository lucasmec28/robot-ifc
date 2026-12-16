using System;
using System.Collections.Generic;
using System.Linq;
using System.Text.RegularExpressions;
using Autodesk.Revit.DB;
using Autodesk.Revit.DB.Structure.StructuralSections;

namespace RobotBarras
{
    static class Catalog
    {
        static double ReadLength(Parameter p)
        {
            if (p == null || !p.HasValue || p.StorageType != StorageType.Double ||
                !p.Definition.GetDataType().Equals(SpecTypeId.Length)) return 0;
            return Math.Max(0, p.AsDouble() * 304.8);
        }

        static double Length(FamilySymbol fs, double current, BuiltInParameter key, params string[] names)
        {
            if (current > 0) return current;
            double builtin = ReadLength(fs.get_Parameter(key));
            if (builtin > 0) return builtin;
            foreach (string name in names)
            {
                var values = fs.GetParameters(name).Select(ReadLength).Where(x => x > 0).Distinct().ToList();
                if (values.Count == 1) return values[0];
            }
            return 0;
        }

        public static Item Describe(FamilySymbol fs)
        {
            var v = new Item { Id=fs.Id.Value, Family=fs.FamilyName.Trim(), Name=fs.Name.Trim(),
                Column=fs.Category.Id.Value == (long)BuiltInCategory.OST_StructuralColumns, Shape="?" };
            try
            {
                using (var s = fs.CanHaveStructuralSection() ? fs.GetStructuralSection() : null)
                {
                    if (s != null)
                    {
                        switch (s.StructuralSectionShape)
                        {
                            case StructuralSectionShape.IWideFlange:
                            case StructuralSectionShape.IParallelFlange:
                            case StructuralSectionShape.ISlopedFlange: v.Shape="W"; break;
                            case StructuralSectionShape.LAngle: v.Shape="L"; break;
                            case StructuralSectionShape.CParallelFlange:
                            case StructuralSectionShape.CSlopedFlange: v.Shape="U"; break;
                        }
                        var r = s as StructuralSectionRectangular;
                        var t = s as StructuralSectionHotRolled;
                        if (r != null) { v.H=r.Height*304.8; v.B=r.Width*304.8; }
                        if (t != null) { v.Tw=t.WebThickness*304.8; v.Tf=t.FlangeThickness*304.8; }
                    }
                }
            }
            catch (Autodesk.Revit.Exceptions.InvalidOperationException) { /* custom family */ }
            // Legacy office families can expose dimensions only as type parameters.
            if (v.Shape == "?")
            {
                var m = Regex.Match(v.Name.ToUpperInvariant(), @"^(W|IPE|HEA|HEB|HEM|I|L|UPE|UPN|C|U)\s*\d");
                if (m.Success)
                {
                    string c = m.Value.Substring(0,1);
                    v.Shape = c == "L" ? "L" : c == "C" || c == "U" ? "U" : "W";
                }
            }
            v.H = Length(fs,v.H,BuiltInParameter.STRUCTURAL_SECTION_COMMON_HEIGHT,"d","h","H","Altura","Height","D");
            v.B = Length(fs,v.B,BuiltInParameter.STRUCTURAL_SECTION_COMMON_WIDTH,"bf","b","B","Largura","Width","bf1");
            v.Tw = Length(fs,v.Tw,BuiltInParameter.STRUCTURAL_SECTION_ISHAPE_WEBTHICKNESS,"tw","Tw","tw1","Espessura da alma","Web Thickness","t");
            v.Tf = Length(fs,v.Tf,BuiltInParameter.STRUCTURAL_SECTION_ISHAPE_FLANGETHICKNESS,"tf","Tf","tf1","Espessura da mesa","Flange Thickness","t");
            if (v.Shape=="L" && v.Tw>0 && v.Tf==0) v.Tf=v.Tw;
            return v;
        }

        public static List<Item> Collect(Document doc, string prefix)
        {
            var filter = new ElementMulticategoryFilter(new List<BuiltInCategory>{
                BuiltInCategory.OST_StructuralColumns, BuiltInCategory.OST_StructuralFraming });
            return new FilteredElementCollector(doc).OfClass(typeof(FamilySymbol)).WherePasses(filter)
                .Cast<FamilySymbol>().Where(s => s.FamilyName.Trim().StartsWith(prefix,StringComparison.OrdinalIgnoreCase))
                .Select(Describe).ToList();
        }

        class DuplicatePolicy : IDuplicateTypeNamesHandler
        {
            public DuplicateTypeAction OnDuplicateTypeNamesFound(DuplicateTypeNamesHandlerArgs args)
            {
                // Existing dependencies stay unchanged. Re-check copied symbol geometry afterward.
                return DuplicateTypeAction.UseDestinationTypes;
            }
        }

        public static Dictionary<Item, FamilySymbol> Load(Document from, Document to, IEnumerable<Item> requested)
        {
            var selected=requested.Distinct().ToList();
            if (from.Equals(to))
                return selected.ToDictionary(i=>i,i=>(FamilySymbol)to.GetElement(new ElementId(i.Id)));
            using (var opt=new CopyPasteOptions())
            {
                opt.SetDuplicateTypeNamesHandler(new DuplicatePolicy());
                ElementTransformUtils.CopyElements(from, selected.Select(i=>new ElementId(i.Id)).ToList(),
                    to,Transform.Identity,opt);
            }
            to.Regenerate();
            var dest=Collect(to,"");
            return selected.ToDictionary(i=>i,i=>{
                var items=dest.Where(x=>x.Family==i.Family && x.Name==i.Name && x.Column==i.Column).ToList();
                if (items.Count!=1 || items[0].Shape!=i.Shape ||
                    (i.H>0 && Math.Abs(items[0].H-i.H)>0.01) || (i.B>0 && Math.Abs(items[0].B-i.B)>0.01)
                    || (i.Tw>0 && Math.Abs(items[0].Tw-i.Tw)>0.01) || (i.Tf>0 && Math.Abs(items[0].Tf-i.Tf)>0.01))
                    throw new InvalidOperationException("Tipo ausente ou diferente no destino: " + i);
                return (FamilySymbol)to.GetElement(new ElementId(items[0].Id));
            });
        }
    }
}
