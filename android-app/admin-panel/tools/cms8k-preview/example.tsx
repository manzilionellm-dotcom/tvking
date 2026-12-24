// Ce point d’entrée indépendant ne charge ni le routeur, ni l’annuaire, ni l’API Atlas.
import { createRoot } from 'react-dom/client';
import { CmsBoard } from '../../src/components/CmsBoard';
import { currentDay, parseSnapshot } from '../../src/lib/cms8k';
import './example.css';

const date = currentDay();
const shift = (days:number) => new Date(Date.parse(date)+days*86400000).toISOString().slice(0,10);
const systems = ['M3U','MAG','E2'];
const events = ['Demo','New','Renew'];
const example = parseSnapshot(JSON.stringify({
  format:'atlas-cms-v1', date, credits:50,
  lines:Array.from({length:18}, (_, i) => ({
    ref:'L'+(801+i), end:'X'+(100+i), system:systems[i%3],
    expires:shift(i<14 ? i%11 : -2), created:shift(-28),
    status:i===17?'disabled':i>=14?'expired':i%11<3?'soon':'active',
    online:i<4, event:events[i%3],
  })),
  operations:Array.from({length:27}, (_,i) => ({
    date:shift(-Math.floor(i/5)), system:systems[(i+1)%3],
    event:events[i%3], cost:i===5?null:i%3,
  })),
  bouquets:['Exemple · France et monde', 'Exemple · Famille', 'Exemple · Cinéma et séries'],
}));

createRoot(document.getElementById('exemple')!).render(<CmsBoard demo initial={example} />);
