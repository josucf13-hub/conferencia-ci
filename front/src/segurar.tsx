// O botão de segurar por 1 segundo (docs/telas.md): Cheguei, Liberado e a saída para a coleta. Toque curto não faz nada,
// só ensina. Quem usa leitor de tela ou teclado não segura: o "ativar" deles já é uma escolha, e vale na hora.
import { useState } from 'react';
import { Pressable, StyleSheet, Text, View, type GestureResponderEvent } from 'react-native';

import { e } from './pecas';
import { cor, espaco, letra, raio } from './tema';

export function Segurar({ texto, acao, ocupado }: { texto: string; acao: () => void; ocupado?: boolean }) {
  const [dica, setDica] = useState(false);
  const rodar = () => {
    setDica(false);
    if (!ocupado) acao();
  };
  // Na web, o clique do leitor de tela e o do teclado não têm ponteiro: chegam com `detail` 0.
  const tocar = (ev: GestureResponderEvent) => ((ev.nativeEvent as unknown as UIEvent)?.detail === 0 ? rodar() : setDica(true));
  return (
    <View style={{ gap: 8 }}>
      <Pressable
        role="button"
        aria-label={texto}
        accessibilityHint="Segure por 1 segundo"
        aria-disabled={ocupado}
        disabled={ocupado}
        delayLongPress={1000}
        onLongPress={rodar}
        onPress={tocar}
        accessibilityActions={[{ name: 'activate', label: texto }]}
        onAccessibilityAction={rodar}
        style={({ pressed }) => [estilo.botao, pressed && estilo.segurando, ocupado && { opacity: 0.6 }]}
      >
        {({ pressed }) => <Text style={estilo.texto}>{pressed ? 'Continue segurando' : texto}</Text>}
      </Pressable>
      <Text role={dica ? 'alert' : undefined} style={[e.apoio, { textAlign: 'center' }, dica && { fontWeight: '700', color: cor.tinta }]}>
        Segure o botão por 1 segundo.
      </Text>
    </View>
  );
}

const estilo = StyleSheet.create({
  // Segurar do DESIGN.md: 96 px de altura, o raio da placa e a letra de título.
  // userSelect: segurar no texto abriria a seleção do navegador no lugar do botão.
  botao: { minHeight: 96, borderRadius: raio.placa, backgroundColor: cor.acao, alignItems: 'center', justifyContent: 'center', padding: espaco.placa, userSelect: 'none' },
  segurando: { backgroundColor: cor.acaoForte },
  texto: { color: cor.sobreAcao, fontFamily: letra.titulo, fontWeight: letra.pesoTitulo, fontSize: 27, lineHeight: 32, textAlign: 'center', userSelect: 'none' },
});
