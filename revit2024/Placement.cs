using System;
using System.Collections.Generic;
using System.Linq;
using Autodesk.Revit.DB;
using Autodesk.Revit.DB.Structure;
using Bip = Autodesk.Revit.DB.BuiltInParameter;

namespace RobotBarras
{
    static class Placement
    {
        const double Mm=304.8;
        static XYZ A(Bar b) { return new XYZ(b.X1/Mm,b.Y1/Mm,b.Z1/Mm); }
        static XYZ B(Bar b) { return new XYZ(b.X2/Mm,b.Y2/Mm,b.Z2/Mm); }

        static void Set(FamilyInstance i,Bip key,double value)
        {
            var p=i.get_Parameter(key);
            if(p!=null && !p.IsReadOnly && p.StorageType==StorageType.Double) p.Set(value);
        }
        static void Origin(FamilyInstance i,Bip key,int value)
        {
            var p=i.get_Parameter(key);
            if(p!=null && !p.IsReadOnly && p.StorageType==StorageType.Integer) p.Set(value);
        }

        public static FamilyInstance Create(Document doc,Bar b,FamilySymbol fs,bool column,List<Level> levels)
        {
            var a=A(b);
            var z=B(b);
            if(a.DistanceTo(z)<=doc.Application.ShortCurveTolerance)
                throw new InvalidOperationException("Eixo inferior ao comprimento mínimo aceito pelo Revit.");
            var low=a.Z<=z.Z?a:z;
            var high=a.Z<=z.Z?z:a;
            var level=levels.OrderBy(l=>Math.Abs(l.ProjectElevation-low.Z)).First();
            if(column)
            {
                if(Math.Abs(low.X-high.X)>0.01/Mm || Math.Abs(low.Y-high.Y)>0.01/Mm)
                    throw new InvalidOperationException("O pilar não é vertical.");
                level=levels.Take(levels.Count-1).OrderBy(l=>Math.Abs(l.ProjectElevation-low.Z)).First();
                var top=levels.Where(l=>l.ProjectElevation>level.ProjectElevation).OrderBy(l=>Math.Abs(l.ProjectElevation-high.Z)).First();
                var i=doc.Create.NewFamilyInstance(new XYZ(low.X,low.Y,level.ProjectElevation),fs,level,StructuralType.Column);
                if(i==null) throw new InvalidOperationException("Falha ao criar o pilar.");
                i.get_Parameter(Bip.FAMILY_TOP_LEVEL_PARAM).Set(top.Id);
                Set(i,Bip.FAMILY_TOP_LEVEL_OFFSET_PARAM,high.Z-top.ProjectElevation);
                Set(i,Bip.FAMILY_BASE_LEVEL_OFFSET_PARAM,low.Z-level.ProjectElevation);
                return i;
            }
            var line=Line.CreateBound(a,z);
            var kind=b.Profile.Role=="beam" ? StructuralType.Beam : StructuralType.Brace;
            var inst=doc.Create.NewFamilyInstance(line,fs,level,kind);
            if(inst==null) throw new InvalidOperationException("A família recusou o eixo.");
            StructuralFramingUtils.DisallowJoinAtEnd(inst,0);
            StructuralFramingUtils.DisallowJoinAtEnd(inst,1);
            Origin(inst,Bip.Y_JUSTIFICATION,(int)YJustification.Origin);
            Origin(inst,Bip.Z_JUSTIFICATION,(int)ZJustification.Origin);
            Set(inst,Bip.Y_OFFSET_VALUE,0);
            Set(inst,Bip.Z_OFFSET_VALUE,0);
            Set(inst,Bip.START_EXTENSION,0);
            Set(inst,Bip.END_EXTENSION,0);
            var lc=inst.Location as LocationCurve;
            if(lc!=null) lc.Curve=line;
            return inst;
        }

        static XYZ Target(Bar b)
        {
            // Same local axes as the RV6 viewer. Preserve the directed start and end.
            XYZ axis=(B(b)-A(b)).Normalize();
            XYZ width=XYZ.BasisZ.CrossProduct(axis);
            if(width.GetLength()<2e-6) width=XYZ.BasisY-axis*axis.Y;
            width=width.Normalize();
            return width*Math.Cos(b.Gamma)+axis.CrossProduct(width)*Math.Sin(b.Gamma);
        }
        static double Error(FamilyInstance i,Bar b,bool column)
        {
            var transform=i.GetTransform();
            XYZ axis=column ? XYZ.BasisZ : transform.BasisX;
            XYZ width=column ? transform.BasisX : transform.BasisY;
            XYZ desired=Target(b);
            return Math.Atan2(axis.DotProduct(width.CrossProduct(desired)),width.DotProduct(desired));
        }
        public static void Align(FamilyInstance i, Bar b,bool column)
        {
            double angle=Error(i,b,column);
            if(Math.Abs(angle)<1e-7) return;
            if(column)
                ElementTransformUtils.RotateElement(i.Document,i.Id,Line.CreateUnbound(A(b),XYZ.BasisZ),angle);
            else
            {
                var p=i.get_Parameter(Bip.STRUCTURAL_BEND_DIR_ANGLE);
                if(p!=null && !p.IsReadOnly) p.Set(p.AsDouble()+angle);
            }
        }

        public static bool Check(FamilyInstance i,Bar b,bool column)
        {
            var a=A(b);
            var z=B(b);
            double error;
            if(column)
            {
                var p=((LocationPoint)i.Location).Point;
                var baseLevel=(Level)i.Document.GetElement(i.get_Parameter(Bip.FAMILY_BASE_LEVEL_PARAM).AsElementId());
                var topLevel=(Level)i.Document.GetElement(i.get_Parameter(Bip.FAMILY_TOP_LEVEL_PARAM).AsElementId());
                var bottom=new XYZ(p.X,p.Y,baseLevel.ProjectElevation+i.get_Parameter(Bip.FAMILY_BASE_LEVEL_OFFSET_PARAM).AsDouble());
                var top=new XYZ(p.X,p.Y,topLevel.ProjectElevation+i.get_Parameter(Bip.FAMILY_TOP_LEVEL_OFFSET_PARAM).AsDouble());
                error=Math.Max(bottom.DistanceTo(a.Z<z.Z?a:z),top.DistanceTo(a.Z<z.Z?z:a));
            }
            else
            {
                var curve=((LocationCurve)i.Location).Curve;
                var x=curve.GetEndPoint(0);
                var y=curve.GetEndPoint(1);
                error=Math.Min(Math.Max(x.DistanceTo(a),y.DistanceTo(z)),Math.Max(x.DistanceTo(z),y.DistanceTo(a)));
            }
            if(error*Mm>1) throw new InvalidOperationException("Desvio de eixo acima de 1 mm. Confira o tipo e os níveis.");
            var transform=i.GetTransform();
            XYZ width=column ? transform.BasisX : transform.BasisY;
            return width.AngleTo(Target(b))<0.001;
        }
    }
}
