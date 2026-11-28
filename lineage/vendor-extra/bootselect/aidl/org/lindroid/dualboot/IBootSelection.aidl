package org.lindroid.dualboot;

import org.lindroid.dualboot.ILocalReboot;

interface IBootSelection {
    String getStatus();
    String requestReboot(String osId, ILocalReboot localReboot);
}
