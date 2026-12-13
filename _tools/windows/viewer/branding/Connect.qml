import QtQuick
import Quickshell
import Quickshell.Io
import Quickshell.Hyprland
import Quickshell.Wayland

ShellRoot {
    id: root
    property bool authPending: false
    property bool uncovered: false
    property bool finished: false
    property real fade: 1
    function reveal() {
        if (finished) return
        finished = true
        exitFade.start()
    }
    NumberAnimation {
        id: exitFade
        target: root; property: "fade"
        to: 0; duration: 200
        easing.type: Easing.OutCubic
        onFinished: Qt.quit()
    }
    Process {
        running: true
        command: [decodeURIComponent(Qt.resolvedUrl("watch-frame").toString()).replace(/^file:\/\//, "")]
        stdout: SplitParser {
            onRead: message => {
                if (message === "first-frame") console.info("First Windows frame received")
                if (message === "taskbar") console.info("Windows taskbar ready; revealing desktop")
                if (message === "unconfirmed") {
                    root.uncovered = true
                    console.info("Showing Windows while waiting for sign-in confirmation")
                }
                if (message === "connected") root.uncovered = false
                if (message === "logged-on") console.info("RDP confirmed Windows sign-in with the taskbar hidden")
                if (message === "auth") root.authPending = true
                if (message === "waiting") root.authPending = false
            }
        }
        onExited: root.reveal()
    }
    Timer { interval: 300000; running: !root.uncovered; onTriggered: root.reveal() }

    Variants {
        model: Quickshell.screens
        PanelWindow {
            id: cover
            required property var modelData
            readonly property var monitor: Hyprland.monitorFor(modelData)
            readonly property var workspace: monitor ? monitor.activeWorkspace : null
            screen: modelData
            visible: !!workspace && workspace.id === 5 && !root.authPending && !root.uncovered
            anchors { top: true; bottom: true; left: true; right: true }
            exclusionMode: ExclusionMode.Ignore
            WlrLayershell.namespace: "richyvm-signing-in"
            WlrLayershell.layer: WlrLayer.Overlay
            WlrLayershell.keyboardFocus: WlrKeyboardFocus.None
            mask: Region {}
            color: "transparent"
            Rectangle {
                anchors.fill: parent
                opacity: root.fade
                gradient: Gradient {
                    GradientStop { position: 0; color: "#2a322c" }
                    GradientStop { position: 1; color: "#15121b" }
                }
                Text {
                    text: "Richy  /  Windows"
                    color: "#f5efe8"
                    font.pixelSize: Math.min(44, width / 16)
                    horizontalAlignment: Text.AlignHCenter
                    verticalAlignment: Text.AlignVCenter
                    id: brand
                    width: Math.min(parent.width * 0.86, 700)
                    height: width * 190 / 810
                    anchors.centerIn: parent
                    anchors.verticalCenterOffset: -20
                }
                Row {
                    anchors.top: brand.bottom
                    anchors.topMargin: 14
                    anchors.horizontalCenter: parent.horizontalCenter
                    spacing: 12
                    Item {
                        width: 17; height: 17
                        anchors.verticalCenter: parent.verticalCenter
                        Repeater {
                            model: 8
                            Rectangle {
                                required property int index
                                width: 3.4; height: width; radius: width / 2
                                x: 7 + 6.5 * Math.cos(index * Math.PI / 4)
                                y: 7 + 6.5 * Math.sin(index * Math.PI / 4)
                                color: "#9bd8eb"; opacity: (index+1)/8
                            }
                        }
                        NumberAnimation on rotation {
                            running: cover.visible
                            from: 0; to: 360; duration: 1080
                            loops: Animation.Infinite
                        }
                    }
                    Text {
                        text: "Signing in"
                        font.family: "Noto Sans"; font.pixelSize: 17
                        color: "#f6edde"
                    }
                }
            }
        }
    }
}
