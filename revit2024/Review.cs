using System;
using System.Collections.Generic;
using System.Drawing;
using System.Linq;
using System.Windows.Forms;

namespace RobotBarras
{
    internal class Review : Form
    {
        public Dictionary<Profile,Item> Selection = new Dictionary<Profile,Item>();
        readonly Dictionary<Profile,ComboBox> boxes = new Dictionary<Profile,ComboBox>();
        readonly CheckBox partial = new CheckBox { Text = "Permitir importação parcial, deixando os grupos pendentes de fora", AutoSize = true };
        readonly Label status = new Label { AutoSize=true, Margin=new Padding(8,9,4,5) };
        readonly Button submit = new Button { Text="Importar barras", AutoSize=true, Padding=new Padding(6,4,6,4) };

        public Review(Package package,List<Item> catalog, string library)
        {
            Text="Robot  /  Revit 2024     •     Conferência dos tipos";
            StartPosition=FormStartPosition.CenterScreen;
            Font=new Font("Segoe UI",9);
            Size=new Size(Math.Min(1220,Screen.PrimaryScreen.WorkingArea.Width-30),
                          Math.Min(700,Screen.PrimaryScreen.WorkingArea.Height-45));
            MinimumSize=new Size(770,420);
            var layout=new TableLayoutPanel { Dock=DockStyle.Fill, ColumnCount=1, RowCount=5, Padding=new Padding(14) };
            layout.ColumnStyles.Add(new ColumnStyle(SizeType.Percent,100));
            layout.RowStyles.Add(new RowStyle(SizeType.AutoSize));
            layout.RowStyles.Add(new RowStyle(SizeType.AutoSize));
            layout.RowStyles.Add(new RowStyle(SizeType.Percent,100));
            layout.RowStyles.Add(new RowStyle(SizeType.AutoSize));
            layout.RowStyles.Add(new RowStyle(SizeType.AutoSize));
            Controls.Add(layout);
            layout.Controls.Add(new Label {Text=package.Title+"   •   "+package.Bars.Count+" barras   •   "+library,
                AutoSize=true, Font=new Font(Font,FontStyle.Bold), UseMnemonic=false},0,0);
            layout.Controls.Add(new Label {Text="Origem interna do projeto. Medidas em mm: altura × largura / alma / mesa. "
                +"Confira orientação e ponto de inserção. Prefixo: "+(package.Prefix==""?"todos":package.Prefix),
                AutoSize=true,Margin=new Padding(3,5,0,12),UseMnemonic=false},0,1);
            var grid=new TableLayoutPanel {Dock=DockStyle.Fill, AutoScroll=true, ColumnCount=3, RowCount=package.Profiles.Count,
                CellBorderStyle=TableLayoutPanelCellBorderStyle.Single};
            grid.ColumnStyles.Add(new ColumnStyle(SizeType.Absolute,225));
            grid.ColumnStyles.Add(new ColumnStyle(SizeType.Percent,63));
            grid.ColumnStyles.Add(new ColumnStyle(SizeType.Percent,37));
            layout.Controls.Add(grid,0,2);
            int i=0;
            foreach(var p in package.Profiles)
            {
                grid.RowStyles.Add(new RowStyle(SizeType.Absolute,74));
                grid.Controls.Add(new Label {Text=p.Name+"  ·  "+p.RolePt+"  ("+p.Count+")\n"+p.Dimensions,
                    Dock=DockStyle.Fill,TextAlign=ContentAlignment.MiddleLeft,UseMnemonic=false},0,i);
                var group=new TableLayoutPanel {ColumnCount=1,RowCount=2,Dock=DockStyle.Fill};
                group.ColumnStyles.Add(new ColumnStyle(SizeType.Percent,100));
                var box=new ComboBox { Dock=DockStyle.Fill, DropDownStyle=ComboBoxStyle.DropDownList,
                    DropDownWidth=640, MaxDropDownItems=16, IntegralHeight=true };
                var dims=new Label { Dock=DockStyle.Fill, UseMnemonic=false };
                group.Controls.Add(box,0,0);
                group.Controls.Add(dims,0,1);
                grid.Controls.Add(group,1,i);
                var note=new Label { Dock=DockStyle.Fill,TextAlign=ContentAlignment.MiddleLeft,UseMnemonic=false };
                grid.Controls.Add(note,2,i++);
                var choices=p.Choices(catalog,package.Prefix);
                box.Items.Add("Pendente  •  escolher um tipo");
                box.Items.AddRange(choices.Cast<object>().ToArray());
                boxes[p]=box;
                var suggested=p.Suggest(choices);
                box.SelectedIndexChanged+=delegate {
                    var item=box.SelectedItem as Item;
                    bool vertical=item!=null && !item.Column && p.Role=="column";
                    bool manual=item!=null && item!=suggested;
                    dims.Text=item==null ? (choices.Count>0 && p.Matches(choices[0]) ? "Por medidas: "+choices[0].Name : "") : item.Dimensions;
                    note.ForeColor=item==null || vertical || manual ? Color.DarkRed : Color.DarkGreen;
                    note.Text=(vertical ? "Quadro estrutural vertical. " : "")+
                        (p.Warning!="" ? p.Warning : item==null ? "Sem escolha única. Confira o tipo."
                        : manual ? "Escolha manual. Confira as medidas." : "Dimensões compatíveis.");
                    UpdateCount();
                };
                box.SelectedIndex=suggested==null ? 0 : choices.IndexOf(suggested)+1;
            }
            layout.Controls.Add(partial,0,3);
            var buttons=new FlowLayoutPanel {Dock=DockStyle.Fill,AutoSize=true,FlowDirection=FlowDirection.RightToLeft};
            var cancel=new Button {Text="Cancelar",DialogResult=DialogResult.Cancel,AutoSize=true,Padding=new Padding(6,4,6,4)};
            buttons.Controls.Add(submit);
            buttons.Controls.Add(cancel);
            buttons.Controls.Add(status);
            layout.Controls.Add(buttons,0,4);
            CancelButton=cancel;
            partial.CheckedChanged+=delegate {UpdateCount();};
            submit.Click+=delegate {
                var review=new List<string>();
                foreach(var row in boxes)
                {
                    var p=row.Key;
                    var s=row.Value.SelectedItem as Item;
                    if(s==null) review.Add(p.Name+"  •  "+p.Count+" de fora");
                    else if(!p.Matches(s) || p.Warning!="" || (p.Role=="column" && !s.Column))
                        review.Add(p.Name+" ("+p.Count+") → "+s+"\n"+s.Dimensions+" mm. "+p.Warning+
                            (p.Role=="column" && !s.Column ? " Usar quadro estrutural vertical." : ""));
                }
                if(review.Count>0 && MessageBox.Show(this,string.Join("\n\n",review.Take(12))+
                    (review.Count>12?"\n… mais "+(review.Count-12)+" grupos":"")+
                    "\n\nConfirmar estas exceções?",Text,MessageBoxButtons.YesNo,MessageBoxIcon.Warning,
                    MessageBoxDefaultButton.Button2)!=DialogResult.Yes) return;
                Selection=boxes.Where(x=>x.Value.SelectedIndex>0).ToDictionary(x=>x.Key,x=>(Item)x.Value.SelectedItem);
                DialogResult=DialogResult.OK;
            };
            UpdateCount();
        }

        void UpdateCount()
        {
            int pending=boxes.Where(row=>row.Value.SelectedIndex<=0).Sum(row=>row.Key.Count);
            int selected=boxes.Keys.Sum(p=>p.Count)-pending;
            status.Text=selected+" selecionadas   •   "+pending+" pendentes";
            submit.Enabled=selected>0 && (pending==0 || partial.Checked);
        }
    }
}
