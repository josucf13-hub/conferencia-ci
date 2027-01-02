// O QR do MDF-e e do CT-e autorizados, em abas, para a fiscalização ler na estrada (o protótipo aprovado).
import { useState } from 'react';
import { Platform, Pressable, StyleSheet, Text, View } from 'react-native';

import { Botao } from '../componentes';
import { botoes, dataHora, e, inteiro, Placa, Recolhido, SeloDaNota, useLargo } from '../pecas';
import { Qr } from '../qr';
import { alvo, cor, raio } from '../tema';
import { estado } from '../ufs';
import { estadoDa, type Agir, type Documento, type Nota } from './comum';
import { baixar, mostrar } from './pdfs';
import * as br from '../formatos';

/** Só o documento que vale na estrada: o MDF-e encerrado ou cancelado sai, e a Nota encerrada ou que ainda espera a
 * averbação (o caminhão não pode sair) não mostra QR. O MDF-e vem primeiro: é o da estrada. */
export const docsComQr = (nota?: Nota) =>
  (nota && nota.situacao !== 'Encerrada' && !estadoDa(nota).esperando ? nota.documentos : [])
    .filter((d) => d.qrcode && d.situacao === 'Autorizado')
    .sort((a, b) => Number(a.tipo !== 'MDF-e') - Number(b.tipo !== 'MDF-e'));

/** O nome curto da aba, que cabe numa linha, e o completo, que vai no título do QR e no leitor de tela. */
export function nomesDaAba(d: Documento, docs: Documento[]) {
  const iguais = docs.filter((x) => x.tipo === d.tipo); // mais de um nas coletas em etapas e nas várias entregas (#57)
  const numero = d.numero ?? iguais.indexOf(d) + 1;
  const artigo = d.tipo === 'NFS-e' ? 'da' : 'do';
  if (iguais.length < 2) return { curto: d.tipo, falado: d.tipo, titulo: `QR ${artigo} ${d.tipo}, ${d.tipo === 'MDF-e' ? 'da viagem' : 'do frete'}` };
  if (d.tipo === 'CT-e' && d.grupo) return { curto: `Entrega ${d.grupo}`, falado: `Entrega ${d.grupo}, CT-e ${numero}`, titulo: `QR do CT-e ${numero}, da entrega ${d.grupo}` };
  const uf = d.tipo === 'MDF-e' ? d.grupo?.split('/')[0] : undefined;
  if (uf && iguais.filter((x) => x.grupo?.split('/')[0] === uf).length === 1)
    return { curto: `MDF-e ${uf}`, falado: `MDF-e ${uf}, número ${numero}`, titulo: `QR do MDF-e ${numero}, para ${estado(uf)}` };
  return { curto: `${d.tipo} ${numero}`, falado: `${d.tipo} ${numero}`, titulo: `QR ${artigo} ${d.tipo} ${numero}, ${d.tipo === 'MDF-e' ? 'da viagem' : 'do frete'}` };
}

export function QrDaNota({ nota, agir }: { nota?: Nota; agir: Agir }) {
  const largo = useLargo();
  const docs = docsComQr(nota);
  const [aba, setAba] = useState(0);
  const d = docs[Math.min(aba, docs.length - 1)];
  if (!nota || !d?.qrcode) return null;
  const repetido = (tipo: string) => docs.filter((x) => x.tipo === tipo).length > 1; // coletas em etapas (#57)
  const chave = (repetido(d.tipo) && d.chave) || undefined;
  return (
    <Placa>
      <View style={e.entre}>
        <SeloDaNota situacao={nota.situacao} evento={nota.evento_pedido} />
        {d.autorizado_em ? <Text style={e.apoio}>{dataHora(d.autorizado_em)}</Text> : null}
      </View>
      {docs.length > 1 ? (
        <View role="tablist" style={{ flexDirection: 'row', flexWrap: 'wrap', gap: 8 }}>
          {docs.map((outro, i) => {
            const nome = nomesDaAba(outro, docs);
            return (
              <Pressable key={outro.chave ?? i} role="tab" aria-label={nome.falado} aria-selected={outro === d} onPress={() => setAba(i)} style={[estilos.aba, outro === d && estilos.marcada]}>
                <Text style={[e.forte, estilos.centro, outro === d && estilos.textoMarcada]}>{inteiro(nome.curto).replace(/ /g, '\u00a0')}</Text>
              </Pressable>
            );
          })}
        </View>
      ) : null}
      <View style={estilos.papel}>
        <Qr texto={d.qrcode} rotulo={repetido(d.tipo) ? nomesDaAba(d, docs).titulo : `QR ${d.tipo === 'NFS-e' ? 'da' : 'do'} ${d.tipo} para a fiscalização`} />
      </View>
      <View>
        <Text style={[e.forte, estilos.centro]}>{nomesDaAba(d, docs).titulo}</Text>
        <Text style={[e.texto, e.tinta2, estilos.centro]}>Mostre na fiscalização.</Text>
      </View>
      {d.chave && d.tipo !== 'NFS-e' ? (
        <Recolhido titulo="Ver os 44 números">
          <Text selectable style={[e.texto, e.numero]}>{br.chave(d.chave)}</Text>
        </Recolhido>
      ) : null}
      {Platform.OS === 'web' ? null : <Botao e={botoes} secundario icone="files" texto="Abrir o PDF" acao={() => mostrar(agir, nota.name, d.tipo, chave)} />}
      <Botao e={botoes} secundario icone="share-2" texto="Mandar o PDF" acao={() => baixar(agir, nota.name, d.tipo, undefined, chave)} />
      {largo ? <Botao e={botoes} secundario icone="download" texto="Baixar XML" acao={() => baixar(agir, nota.name, d.tipo, 'xml', d.chave ?? undefined)} /> : null}
    </Placa>
  );
}

// A aba escolhida como o chip marcado do protótipo: fundo tinta e letra na cor do fundo, de dia e de noite.
const estilos = StyleSheet.create({
  // Sem encolher: a que não cabe desce inteira para a linha de baixo, e o texto fica numa linha só.
  aba: { flexGrow: 1, flexShrink: 0, maxWidth: '100%', minWidth: 96, minHeight: alvo.minimo, paddingHorizontal: 16, borderRadius: raio.redondo, borderWidth: 2, borderColor: cor.linha, alignItems: 'center', justifyContent: 'center' },
  marcada: { backgroundColor: cor.tinta, borderColor: cor.tinta },
  textoMarcada: { color: cor.fundo },
  // O papel do QR é branco também à noite: é o que o leitor da fiscalização precisa.
  papel: { alignSelf: 'center', backgroundColor: '#FFFFFF', borderRadius: 16, maxWidth: '100%' },
  centro: { textAlign: 'center' },
});
