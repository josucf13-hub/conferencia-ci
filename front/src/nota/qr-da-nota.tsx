// O QR do MDF-e e do CT-e autorizados, em abas, para a fiscalização ler na estrada (o protótipo aprovado).
import { useState } from 'react';
import { Platform, Pressable, StyleSheet, Text, View } from 'react-native';

import { Botao } from '../componentes';
import { botoes, dataHora, e, Placa, Recolhido, SeloDaNota, useLargo } from '../pecas';
import { Qr } from '../qr';
import { alvo, cor, raio } from '../tema';
import { estadoDa, type Agir, type Nota } from './comum';
import { comNumero } from './documentos';
import { baixar, mostrar } from './pdfs';
import * as br from '../formatos';

/** Só o documento que vale na estrada: o MDF-e encerrado ou cancelado sai, e a Nota encerrada ou que ainda espera a
 * averbação (o caminhão não pode sair) não mostra QR. O MDF-e vem primeiro: é o da estrada. */
export const docsComQr = (nota?: Nota) =>
  (nota && nota.situacao !== 'Encerrada' && !estadoDa(nota).esperando ? nota.documentos : [])
    .filter((d) => d.qrcode && d.situacao === 'Autorizado')
    .sort((a, b) => Number(a.tipo !== 'MDF-e') - Number(b.tipo !== 'MDF-e'));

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
        <SeloDaNota situacao={nota.situacao} />
        {d.autorizado_em ? <Text style={e.apoio}>{dataHora(d.autorizado_em)}</Text> : null}
      </View>
      {docs.length > 1 ? (
        <View role="tablist" style={{ flexDirection: 'row', flexWrap: 'wrap', gap: 8 }}>
          {docs.map((outro, i) => (
            <Pressable key={outro.chave ?? i} role="tab" aria-selected={outro === d} onPress={() => setAba(i)} style={[estilos.aba, outro === d && estilos.marcada]}>
              <Text style={[e.forte, outro === d && estilos.textoMarcada]}>{repetido(outro.tipo) ? comNumero(outro, outro.numero ?? i + 1) : outro.tipo}</Text>
            </Pressable>
          ))}
        </View>
      ) : null}
      <View style={estilos.papel}>
        <Qr texto={d.qrcode} rotulo={`QR ${d.tipo === 'NFS-e' ? 'da' : 'do'} ${d.tipo} para a fiscalização`} />
      </View>
      <View>
        <Text style={[e.forte, estilos.centro]}>{d.tipo === 'MDF-e' ? 'QR do MDF-e, da viagem' : `QR ${d.tipo === 'NFS-e' ? 'da' : 'do'} ${d.tipo}, do frete`}</Text>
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
  aba: { flex: 1, minWidth: 96, minHeight: alvo.minimo, paddingHorizontal: 16, borderRadius: raio.redondo, borderWidth: 2, borderColor: cor.linha, alignItems: 'center', justifyContent: 'center' },
  marcada: { backgroundColor: cor.tinta, borderColor: cor.tinta },
  textoMarcada: { color: cor.fundo },
  // O papel do QR é branco também à noite: é o que o leitor da fiscalização precisa.
  papel: { alignSelf: 'center', backgroundColor: '#FFFFFF', borderRadius: 16, maxWidth: '100%' },
  centro: { textAlign: 'center' },
});
