// A política de privacidade e o pedido de exclusão de conta (#126): páginas públicas do servidor, que a Apple e o Google
// pedem dentro do app e na ficha da loja. Abrem no navegador, sem login.
import { View } from 'react-native';

import { LinkTexto } from './pecas';
import { ORIGEM } from './servidor';

export function LinksLegais() {
  return (
    <View style={{ gap: 8 }}>
      <LinkTexto href={`${ORIGEM}/privacidade`} texto="Política de privacidade" />
      <LinkTexto href={`${ORIGEM}/excluir-conta`} texto="Como excluir a conta, também pelo navegador" />
    </View>
  );
}
