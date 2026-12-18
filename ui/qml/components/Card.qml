import QtQuick
import ".."

// 圆角卡片容器：MAA 里的基本分区单位（#26262A / 圆角 8 / 1px 描边）。
// 内容按列排，间距由 spacing 控制；用了默认属性透传，可以直接在里面堆子项。
Rectangle {
    id: card

    default property alias content: column.data
    property int padding: Theme.pad
    property int spacing: 12
    property bool flat: false          // 嵌在卡片里的次级分区用 flat：去掉描边

    color: Theme.card
    radius: Theme.radius
    border.width: card.flat ? 0 : 1
    border.color: Theme.border

    implicitWidth: column.implicitWidth + card.padding * 2
    implicitHeight: column.implicitHeight + card.padding * 2

    Column {
        id: column
        x: card.padding
        y: card.padding
        width: Math.max(0, card.width - card.padding * 2)
        spacing: card.spacing
    }
}
