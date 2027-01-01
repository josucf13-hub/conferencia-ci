// O que tira alguém ou alguma coisa pergunta antes: o primeiro toque só mostra a pergunta, e o segundo confirma.
import { useState } from 'react';
import { Pressable, Text, View } from 'react-native';

import { Botao, estilos } from './componentes';
import { botoes } from './pecas';
import { alvo } from './tema';

/** `nome`: o do botão para quem ouve a tela. `texto`: o que aparece, se for mais curto. `depois`: o que acontece ao confirmar.
 * `botao`: com a cara de botão, na ficha; sem ele, um link na linha. */
export function ComPergunta({ nome, texto = nome, depois, acao, botao }: { nome: string; texto?: string; depois: string; acao: () => unknown; botao?: boolean }) {
  const [perguntando, setPerguntando] = useState(false);
  if (!perguntando && botao) return <Botao e={botoes} secundario nome={nome} texto={texto} acao={() => setPerguntando(true)} />;
  if (!perguntando)
    return (
      <Pressable role="button" aria-label={nome} onPress={() => setPerguntando(true)} style={{ minHeight: alvo.minimo, justifyContent: 'center' }}>
        <Text style={estilos.link}>{texto}</Text>
      </Pressable>
    );
  return (
    <View style={{ width: '100%', gap: 8 }}>
      <Text role="alert" style={estilos.ajuda}>{`${nome}? ${depois}`}</Text>
      <Botao e={botoes} secundario texto="Sim, confirmar" acao={() => (setPerguntando(false), acao())} />
      <Botao e={botoes} secundario texto="Voltar" acao={() => setPerguntando(false)} />
    </View>
  );
}
