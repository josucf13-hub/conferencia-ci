// O atendimento, à vista antes e depois de entrar (Lei DF 6.481/2020, art. 1º). Os dados são os de Operadora do App e vêm no
// index.html (rota/web.py), como a marca: aparecem também sem sinal.
import { Linking } from 'react-native';

import { LinhaLink, Placa } from './pecas';
import { LinkLegal } from './termos';

type Contato = { email: string; telefone: string; ligar: string };

export function Suporte({ titulo }: { titulo: string }) {
  const contato = (globalThis as { rota?: { suporte?: Contato | null } }).rota?.suporte;
  return (
    <Placa titulo={titulo}>
      {contato ? (
        <>
          <LinhaLink
            icone="smartphone"
            titulo={`Ligar para\n${contato.telefone}`}
            sub="SAC: de segunda a sexta, das 10h às 18h, no horário de Brasília, menos nos feriados nacionais."
            acao={() => void Linking.openURL(`tel:${contato.ligar}`)}
          />
          <LinhaLink icone="send" titulo={contato.email} sub="A qualquer hora. Respondemos em até 5 dias corridos." acao={() => void Linking.openURL(`mailto:${contato.email}`)} />
        </>
      ) : (
        <LinkLegal endereco="termos" texto="Ver o e-mail e o telefone do suporte" />
      )}
    </Placa>
  );
}
