// O campo de data: "Hoje" e "Amanhã" num toque e, nos outros dias, o calendário do aparelho. O valor é sempre AAAA-MM-DD.
import { createElement, useState } from 'react';
import { Platform, Pressable, StyleSheet, Text, View } from 'react-native';

import { Campo, estilos } from './componentes';
import { alvo } from './tema';

type Estilos = Parameters<typeof Campo>[0]['e'];

/** O dia do aparelho, sem passar pelo UTC: às 22h de Brasília ainda é hoje. */
export function dia(depois = 0) {
  const d = new Date();
  d.setDate(d.getDate() + depois);
  return [d.getFullYear(), d.getMonth() + 1, d.getDate()].map((n) => String(n).padStart(2, '0')).join('-');
}

/** Sem o calendário do navegador, a pessoa digita dd/mm/aaaa; o valor só sai com a data inteira. */
function DataDigitada({ valor, mudar, ...campo }: Parameters<typeof Campo>[0]) {
  const [digitos, setDigitos] = useState('');
  const iso = (d: string) => (d.length === 8 ? `${d.slice(4)}-${d.slice(2, 4)}-${d.slice(0, 2)}` : '');
  const atual = iso(digitos) === (valor ?? '') ? digitos : valor!.split('-').reverse().join('');
  return <Campo {...campo} formato="data" valor={atual} mudar={(d) => (setDigitos(d), mudar(iso(d)))} />;
}

export function CampoData(props: { rotulo: string; valor?: string | null; mudar: (v: string) => void; erro?: string; atalhos?: boolean; e?: Estilos }) {
  const { rotulo, valor, mudar, erro, atalhos, e = estilos as NonNullable<Estilos> } = props;
  return (
    <View>
      {Platform.OS === 'web' ? (
        <View style={e.campo}>
          <Text style={e.rotulo ?? e.texto}>{rotulo}</Text>
          {createElement('input', {
            type: 'date', 'aria-label': rotulo, 'aria-invalid': erro ? true : undefined, value: valor ?? '',
            onChange: (ev: { target: { value: string } }) => mudar(ev.target.value),
            // Fora do React Native, lineHeight em número é multiplicador: o campo ficaria com meia tela.
            style: { ...StyleSheet.flatten(e.entrada as object), lineHeight: 'normal', padding: '12px 16px', boxSizing: 'border-box', width: '100%', borderStyle: 'solid' },
          })}
          {erro ? <Text role="alert" style={estilos.erro}>{erro}</Text> : null}
        </View>
      ) : <DataDigitada e={e} rotulo={rotulo} valor={valor} mudar={mudar} erro={erro} />}
      {atalhos ? (
        <View style={{ flexDirection: 'row', gap: 24 }}>
          {['Hoje', 'Amanhã'].map((nome, i) => (
            <Pressable key={nome} role="button" aria-label={`${nome}: ${rotulo}`} onPress={() => mudar(dia(i))} style={{ minHeight: alvo.minimo, justifyContent: 'center' }}>
              <Text style={estilos.link}>{nome}</Text>
            </Pressable>
          ))}
        </View>
      ) : null}
    </View>
  );
}
