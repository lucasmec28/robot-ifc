using System;
using System.IO;
using System.Collections.Generic;
using System.Linq;
using Autodesk.Revit.Attributes;
using Autodesk.Revit.DB;
using Autodesk.Revit.DB.Structure;
using Autodesk.Revit.DB.ExtensibleStorage;
using Autodesk.Revit.UI;
using Forms = System.Windows.Forms;
using Bip = Autodesk.Revit.DB.BuiltInParameter;

namespace RobotBarras
{
    [Transaction(TransactionMode.Manual)]
    public class Importar : IExternalCommand
    {
        const string Caption="Robot - Importar barras";
        static readonly Guid OriginId=new Guid("970285ab-d4be-4108-a5ca-ef1fab098df5");

        static string Choose(string title,string filter)
        {
            using (var f=new Forms.OpenFileDialog {Title=title,Filter=filter,CheckFileExists=true,RestoreDirectory=true})
                return f.ShowDialog()==Forms.DialogResult.OK ? f.FileName : null;
        }

        public Result Execute(ExternalCommandData data, ref string message, ElementSet elements)
        {
            var ui=data.Application;
            var doc=ui.ActiveUIDocument==null ? null : ui.ActiveUIDocument.Document;
            if(doc==null || doc.IsFamilyDocument || doc.IsReadOnly || ui.Application.VersionNumber!="2024")
            {
                TaskDialog.Show(Caption,"Abra um projeto de destino editável no Revit 2024.");
                return Result.Cancelled;
            }
            Document opened=null;
            try
            {
                string file=Choose("Selecione as barras exportadas pelo Robot IFC","Barras para Revit 2024 (*.r24)|*.r24");
                if(file==null) return Result.Cancelled;
                var pkg=Package.Read(file);
                var src=doc;
                using(var ask=new TaskDialog(Caption))
                {
                    ask.MainInstruction="De onde vêm os tipos estruturais?";
                    ask.MainContent="Destino: "+doc.Title+". Os eixos usam a origem interna. Use um projeto novo para receber apenas as barras.";
                    ask.AddCommandLink(TaskDialogCommandLinkId.CommandLink1,"Usar as famílias já carregadas no destino");
                    ask.AddCommandLink(TaskDialogCommandLinkId.CommandLink2,"Escolher outro RVT 2024 como biblioteca",
                        "Copia os tipos selecionados e suas dependências. Preserva o projeto de origem.");
                    ask.CommonButtons=TaskDialogCommonButtons.Cancel;
                    var choice=ask.Show();
                    if(choice==TaskDialogResult.CommandLink2)
                    {
                        string path=Choose("Modelo com as famílias","Projetos Revit (*.rvt)|*.rvt");
                        if(path==null) return Result.Cancelled;
                        src=ui.Application.Documents.Cast<Document>().FirstOrDefault(d =>
                            string.Equals(path,d.PathName,StringComparison.OrdinalIgnoreCase));
                        if(src==null)
                        {
                            using(var info=BasicFileInfo.Extract(path))
                            {
                                if(info.Format!="2024") throw new InvalidDataException("A biblioteca deve estar salva como RVT 2024.");
                                if(info.IsWorkshared) throw new InvalidDataException(
                                    "Abra uma cópia local ou desanexada da biblioteca antes de selecioná-la.");
                            }
                            opened=src=ui.Application.OpenDocumentFile(path);
                        }
                    }
                    else if(choice!=TaskDialogResult.CommandLink1) return Result.Cancelled;
                }
                var catalog=Catalog.Collect(src,pkg.Prefix);
                if(catalog.Count==0)
                    throw new InvalidDataException("Nenhum tipo estrutural disponível. Confira a biblioteca e o prefixo informado no aplicativo.");
                Dictionary<Profile,Item> picks;
                using(var dialog=new Review(pkg,catalog,src.Title))
                {
                    if(dialog.ShowDialog()!=Forms.DialogResult.OK) return Result.Cancelled;
                    picks=dialog.Selection;
                }
                return Import(doc,src,pkg,picks);
            }
            catch(Autodesk.Revit.Exceptions.OperationCanceledException) { return Result.Cancelled; }
            catch(Exception e) { message=e.Message; return Result.Failed; }
            finally { if(opened!=null && opened.IsValidObject) opened.Close(false); }
        }

        static Schema Origin()
        {
            var schema=Schema.Lookup(OriginId);
            if(schema!=null) return schema;
            using(var builder=new SchemaBuilder(OriginId))
            {
                builder.SetSchemaName("RobotBarrasV1");
                builder.SetReadAccessLevel(AccessLevel.Public);
                builder.SetWriteAccessLevel(AccessLevel.Public);
                builder.AddSimpleField("Source",typeof(string));
                builder.AddSimpleField("Number",typeof(int));
                builder.AddSimpleField("Material",typeof(string));
                builder.AddSimpleField("Section",typeof(string));
                return builder.Finish();
            }
        }

        static void Tag(FamilyInstance inst, Schema schema, string source, Bar b)
        {
            var record=new Entity(schema);
            record.Set("Source",source);
            record.Set("Number",b.Number);
            record.Set("Material",b.Material);
            record.Set("Section",b.Profile.Name);
            inst.SetEntity(record);
            var mark=inst.get_Parameter(Bip.ALL_MODEL_MARK);
            if(mark!=null && !mark.IsReadOnly) mark.Set("R-"+b.Number);
            var comments=inst.get_Parameter(Bip.ALL_MODEL_INSTANCE_COMMENTS);
            if(comments!=null && !comments.IsReadOnly)
                comments.Set("Robot "+b.Number+" | "+b.Profile.Name+" | "+b.Material+
                    " | nós "+b.N1+" → "+b.N2+" | γ "+(b.Gamma*180/Math.PI).ToString("0.###")+"°");
        }

        static Result Import(Document doc,Document src,Package pkg,Dictionary<Profile,Item> picks)
        {
            var schema=Origin();
            var imported=new HashSet<int>();
            foreach(var inst in new FilteredElementCollector(doc).OfClass(typeof(FamilyInstance))
                .WherePasses(new ExtensibleStorageFilter(OriginId)))
            {
                var x=inst.GetEntity(schema);
                if(x.IsValid() && x.Get<string>("Source")==pkg.Source) imported.Add(x.Get<int>("Number"));
            }
            var all=pkg.Bars.Where(b=>picks.ContainsKey(b.Profile)).ToList();
            var bars=all.Where(b=>!imported.Contains(b.Number)).ToList();
            if(bars.Count==0)
            {
                TaskDialog.Show(Caption,"Todas as barras selecionadas deste RTD já foram importadas.");
                return Result.Cancelled;
            }
            var levels=new FilteredElementCollector(doc).OfClass(typeof(Level)).Cast<Level>().OrderBy(l=>l.ProjectElevation).ToList();
            var mats=new FilteredElementCollector(doc).OfClass(typeof(Material)).Cast<Material>()
                .GroupBy(m=>m.Name.Trim(),StringComparer.OrdinalIgnoreCase).Where(g=>g.Count()==1)
                .ToDictionary(g=>g.Key,g=>g.First().Id,StringComparer.OrdinalIgnoreCase);
            var instances=new Dictionary<Bar,FamilyInstance>();
            var materials=new HashSet<string>();
            var rotations=new List<int>();
            int current=0;
            using(var tr=new Transaction(doc,"Robot | Importar barras"))
            {
                if(tr.Start()!=TransactionStatus.Started) throw new InvalidOperationException("Não foi possível iniciar a importação.");
                try
                {
                    var symbols=Catalog.Load(src,doc,bars.Select(b=>picks[b.Profile]));
                    foreach(var fs in symbols.Values) if(!fs.IsActive) fs.Activate();
                    if(levels.Count==0) levels.Add(Level.Create(doc,0));
                    if(levels.Count==1 && bars.Any(b=>picks[b.Profile].Column))
                        levels.Add(Level.Create(doc,Math.Max(levels[0].ProjectElevation+1,
                            bars.Max(b=>Math.Max(b.Z1,b.Z2))/304.8)));
                    doc.Regenerate();
                    foreach(var b in bars)
                    {
                        current=b.Number;
                        var item=picks[b.Profile];
                        var inst=Placement.Create(doc,b,symbols[item],item.Column,levels);
                        instances.Add(b,inst);
                        Tag(inst,schema,pkg.Source,b);
                        ElementId mat;
                        var param=inst.get_Parameter(Bip.STRUCTURAL_MATERIAL_PARAM);
                        if(!string.IsNullOrEmpty(b.Material) && (!mats.TryGetValue(b.Material,out mat) || param==null ||
                            param.StorageType!=StorageType.ElementId || (!param.AsElementId().Equals(mat) &&
                            (param.IsReadOnly || !param.Set(mat))))) materials.Add(b.Material);
                    }
                    doc.Regenerate();
                    foreach(var pair in instances)
                    {
                        current=pair.Key.Number;
                        Placement.Align(pair.Value,pair.Key,picks[pair.Key.Profile].Column);
                    }
                    doc.Regenerate();
                    foreach(var pair in instances)
                    {
                        current=pair.Key.Number;
                        if(!Placement.Check(pair.Value,pair.Key,picks[pair.Key.Profile].Column)) rotations.Add(current);
                    }
                    current=0;
                    if(tr.Commit()!=TransactionStatus.Committed)
                        throw new InvalidOperationException("O Revit não confirmou a transação.");
                }
                catch(Exception e)
                {
                    if(tr.GetStatus()==TransactionStatus.Started) tr.RollBack();
                    throw new InvalidOperationException((current==0?"Importação":("Barra "+current))+
                        " interrompida. "+e.Message,e);
                }
            }
            TaskDialog.Show(Caption,string.Format("{0} criadas. {1} já importadas. {2} fora da seleção.",
                bars.Count,all.Count-bars.Count,pkg.Bars.Count-all.Count)+
                (materials.Count>0 ? "\nMateriais mantidos apenas como informação do Robot onde não foi possível atribuir: "+
                    string.Join(", ",materials.Take(10)):"")+
                (rotations.Count>0 ? "\nConfira a rotação de "+rotations.Count+" barras, incluindo "+
                    string.Join(", ",rotations.Take(20))+".":"")+
                "\nConfira as seções, os níveis e os eixos antes de salvar o novo RVT.");
            return Result.Succeeded;
        }
    }
}
