import type {ActEntry} from '../../episode/registry';
import {GenericAct} from '../../episode/GenericAct';
import {S02} from './S02';
import {S03} from './S03';
import {S04} from './S04';

/** test040《為什麼 GPU 無法完全取代 CPU？》——v0.4.0 示範集（3D 引擎 2.0）。每一幕自行處理進出場（淡入淡出）。 */
export const TEST040_ACTS: ActEntry[] = [
  {id: 's01', component: GenericAct, transitionIn: 'self'},
  {id: 's02', component: S02, transitionIn: 'self'},
  {id: 's03', component: S03, transitionIn: 'self'},
  {id: 's04', component: S04, transitionIn: 'self'},
  {id: 's05', component: GenericAct, transitionIn: 'self'},
  {id: 's06', component: GenericAct, transitionIn: 'self'},
  {id: 's07', component: GenericAct, transitionIn: 'self'},
];
