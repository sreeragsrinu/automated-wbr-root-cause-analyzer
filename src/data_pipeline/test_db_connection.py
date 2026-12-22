import mysql.connector
from mysql.connector import Error
from getpass import getpass


def test_database_connection():

    connection = None

    try:
        password = getpass("Enter your MySQL root password: ")

        connection = mysql.connector.connect(
            host="127.0.0.1",
            port=3306,
            user="root",
            password=password,
            database="cart_operations_analytics"
        )

        print("\nSUCCESS: Connected to Cart database!")

        cursor = connection.cursor()

        cursor.execute("SELECT VERSION()")
        print("MySQL Version:", cursor.fetchone()[0])

        cursor.execute("SHOW TABLES")

        print("\nDatabase Tables:")
        tables = cursor.fetchall()

        for table in tables:
            print("[OK]", table[0])

        print("\nTotal database objects:", len(tables))

        cursor.close()

    except Error as e:
        print("\nDATABASE CONNECTION FAILED:", e)

    finally:
        if connection and connection.is_connected():
            connection.close()
            print("\nConnection closed.")


if __name__ == "__main__":
    test_database_connection()